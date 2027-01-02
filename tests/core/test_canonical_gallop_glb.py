# SPDX-License-Identifier: GPL-3.0-or-later
"""Source-only checks of the opt-in generated gallop GLB, with synthetic data."""
import copy
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

try:
    import numpy as np
except ModuleNotFoundError:
    np = None


def glb(doc, blob):
    header = json.dumps(doc, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    return (struct.pack("<4sIIII", b"glTF", 2, 28 + len(header) + len(blob),
                        len(header), 0x4E4F534A) + header
            + struct.pack("<II", len(blob), 0x004E4942) + blob)


def synthetic_export():
    """One tiny triangle on a synthetic 52-joint chain, not a production model."""
    blob = bytearray()
    views, accessors = [], []

    def store(array, kind, component=5126):
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append(dict(buffer=0, byteOffset=len(blob), byteLength=array.nbytes))
        blob.extend(array.tobytes())
        n = len(accessors)
        accessors.append(dict(bufferView=n, componentType=component, count=len(array), type=kind))
        return n

    names = ["joint_%d" % i for i in range(52)]
    parents = [None] + names[:-1]
    native = np.tile(np.eye(4), (52, 1, 1))
    native[:, :3, :3] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    ibm = store(np.tile(np.eye(4, dtype="<f4"), (52, 1, 1)), "MAT4")
    attrs = {name: store(np.zeros((3, w), dtype=dtype), kind, c)
             for name, w, kind, dtype, c in (
                 ("POSITION", 3, "VEC3", "<f4", 5126), ("NORMAL", 3, "VEC3", "<f4", 5126),
                 ("TEXCOORD_0", 2, "VEC2", "<f4", 5126), ("JOINTS_0", 4, "VEC4", "<u2", 5123),
                 ("WEIGHTS_0", 4, "VEC4", "<f4", 5126))}
    ix = store(np.array([0, 1, 2], dtype="<u2"), "SCALAR", 5123)
    bounds = np.linspace(1., 14.2, 135)
    frames = bounds[:-1, None] + np.diff(bounds)[:, None] * np.array([0., 1/3, 2/3, 1.])
    y = np.zeros((134, 4, 52, 7))
    y[..., 6] = 1.
    # Constant physical keys, non-constant control handles. This detects a
    # correction that merely flips signs or copies Blender's wrong tangents.
    y[:, 1, :, 3] = .0001
    y[:, 2, :, 3] = -.0001
    tin = store(((bounds - 1.) / 24.).astype("<f4"), "SCALAR")
    chan, samp, rot = [], [], []
    for j in range(52):
        for path, w in (("translation", 3), ("rotation", 4)):
            block = np.zeros((len(bounds), 3, w), dtype="<f4")
            if path == "rotation":
                block[:, 1, 3] = 1
                block[1::2, 1, 3] = -1  # same key orientations, invalid cubic hemisphere
                block[0, 0, 0] = 11  # unused first incoming and last outgoing must stay exact
                block[-1, 2, 0] = 13
            out = store(block.reshape(-1, w), "VEC%d" % w)
            if path == "rotation":
                rot.append(out)
            chan.append(dict(sampler=len(samp), target=dict(node=3 + j, path=path)))
            samp.append(dict(input=tin, output=out, interpolation="CUBICSPLINE"))
    nodes = [dict(children=[1, 2]), dict(mesh=0, skin=0), dict(children=[3])]
    for j, name in enumerate(names):
        nodes.append(dict(name=name, **({"children": [j+4]} if j < 51 else {})))
    doc = dict(asset=dict(version="2.0"), scene=0, scenes=[dict(nodes=[0])], nodes=nodes,
               meshes=[dict(primitives=[dict(material=0, indices=ix, attributes=attrs)])],
               skins=[dict(joints=list(range(3, 55)), inverseBindMatrices=ibm)],
               animations=[dict(name="Run", channels=chan, samplers=samp)],
               materials=[dict(doubleSided=True, pbrMetallicRoughness=dict(
                   baseColorFactor=[.55, .55, .55, 1.], metallicFactor=0, roughnessFactor=.65))],
               bufferViews=views, accessors=accessors, buffers=[dict(byteLength=len(blob))])
    return doc, bytes(blob), (names, parents, native.copy(), native, frames, y), rot


@unittest.skipIf(np is None, "Runs with Blender NumPy and the Python 3.12 coverage job")
class CanonicalGallopGLB(unittest.TestCase):
    def test_all_52_rotations_corrected_and_every_other_byte_preserved(self):
        from blender_adapter.canine_stock_glb import _correct_owned_source
        doc, binary, args, rotations = synthetic_export()
        raw = glb(doc, binary)
        result = _correct_owned_source(raw, *args)
        expected = bytearray(raw)
        off = len(raw) - len(binary)
        f = args[4]
        for i in rotations:
            v = doc["bufferViews"][i]
            k = np.frombuffer(expected, "<f4", count=v["byteLength"]//4,
                              offset=off+v["byteOffset"]).reshape(-1, 3, 4)
            k[1::2, 1] *= -1
            k[:-1, 2, 0] = .0001 * 24. / (f[:, 1] - f[:, 0])
            k[1:, 0, 0] = .0001 * 24. / (f[:, 3] - f[:, 2])
        self.assertNotEqual(raw, result)
        self.assertEqual(bytes(expected), result)
        self.assertEqual(raw, glb(doc, binary))

    def test_rejects_noncanonical_channels_files_and_materials(self):
        from blender_adapter.canine_stock_glb import _correct_owned_source
        doc, binary, args, _ = synthetic_export()
        for what, mutate in (
            ("external buffer", lambda d: d["buffers"][0].update(uri="side.bin")),
            ("sparse accessor", lambda d: d["accessors"][0].update(sparse={})),
            ("overlapping views", lambda d: d["bufferViews"][1].update(byteOffset=0)),
            ("wrong material", lambda d: d["materials"][0]["pbrMetallicRoughness"].update(metallicFactor=.5)),
            ("resampled channel", lambda d: d["animations"][0]["samplers"][0].update(interpolation="LINEAR")),
            ("duplicate channel", lambda d: d["animations"][0]["channels"][2].update(target=dict(node=3, path="translation"))),
            ("aliased output", lambda d: d["animations"][0]["samplers"][1].update(output=0)),
            ("changed bind tree", lambda d: d["nodes"][3].update(children=[5])),
        ):
            with self.subTest(what):
                changed = copy.deepcopy(doc)
                mutate(changed)
                with self.assertRaises(ValueError):
                    _correct_owned_source(glb(changed, binary), *args)
        with self.assertRaises(ValueError):
            _correct_owned_source(glb(doc, binary)[:-4], *args)
        sign_bad = args[-1].copy()
        sign_bad[:, 1, :, 6] = -8.  # keys still match, but a cubic can cross zero
        with self.assertRaises(ValueError):
            _correct_owned_source(glb(doc, binary), *args[:-1], sign_bad)

    # Neither failure should inspect any Blender data. Stubbing the two imported
    # Blender bindings lets this contract run on CI without installing Blender.
    @patch.dict("sys.modules", {"blender_adapter.animation": Mock(),
                                "blender_adapter.animation_records": Mock()})
    def test_new_destination_only_and_invalid_writer_never_leaves_partial_file(self):
        from blender_adapter.canine_stock_glb import write_owned_gallop_glb
        writer = Mock()
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "keep.glb"
            dest.write_bytes(b"user file")
            with self.assertRaises(ValueError):
                write_owned_gallop_glb({"filepath": str(dest)}, None, None, writer)
            writer.assert_not_called()
            self.assertEqual(dest.read_bytes(), b"user file")
            fresh = Path(td) / "fresh.glb"

            def partial(options, _root):
                Path(options["filepath"]).write_bytes(b"incomplete temporary output")
                return {"CANCELLED"}

            with self.assertRaises(ValueError):
                write_owned_gallop_glb({"filepath": str(fresh)}, None, None, partial)
            self.assertEqual(list(Path(td).iterdir()), [dest])

    def test_revised_output_is_off_by_default_and_stable_routes_do_not_call_it(self):
        from blender_adapter.targets import GodotAdapter
        from blender_adapter.core import ValidationIssue
        adapter = object.__new__(GodotAdapter)
        issue = ValidationIssue("export_recipe_identity", "ERROR", "managed model")
        with patch("blender_adapter.targets.recipe_export_issues", return_value=(issue,)), \
             patch("blender_adapter.targets._export_gltf") as writer:
            self.assertFalse(adapter.revised_gallop_glb)
            self.assertEqual(adapter._recipe_issues(None, None), (issue,))
            with self.assertRaisesRegex(ValueError, "managed model"):
                adapter.write({}, None, None)
            writer.assert_not_called()
        with patch("blender_adapter.targets.recipe_export_issues", return_value=()), \
             patch("blender_adapter.targets._export_gltf", return_value={"FINISHED"}) as writer:
            self.assertEqual(adapter.write({"filepath": "stable.glb"}, None, None), {"FINISHED"})
            writer.assert_called_once_with({"filepath": "stable.glb"}, None)


class GallopMenuAndMaterial(unittest.TestCase):
    def test_registered_path_normalization_and_explicit_format(self):
        from blender_adapter.targets import GodotAdapter
        from blender_adapter.canine_gallop_export import eligibility_issues
        from types import SimpleNamespace

        adapter = object.__new__(GodotAdapter)
        adapter.revised_gallop_glb = True
        for path in ("animal.GLB", "animal.glb", "animal"):
            options = adapter.export_options(path)
            self.assertEqual(Path(options["filepath"]).name, "animal.glb")
            self.assertEqual(options["export_format"], "GLB")
        with patch("blender_adapter.canine_identity.asset_recipe_identity", return_value="canine/18/rig-18"), \
             patch("blender_adapter.canine_identity.provider_for_asset",
                   return_value=SimpleNamespace(key="quadruped_v18_preview")):
            issues = eligibility_issues({"body_preset": "standard"}, None, "ANIMATED", path=Path("animal.gltf"))
            self.assertEqual(len(issues), 1)
            self.assertIn("Use Godot, Animated, and a GLB", issues[0].message)

    def test_material_signature_reads_all_sockets_and_relevant_render_flags(self):
        from blender_adapter.quadruped_preview_ownership import _stock_gallop_material_signature as sign
        from types import SimpleNamespace as Obj

        def socket(name, val):
            return Obj(identifier=name, bl_idname="NodeSocketFloat", enabled=True,
                       is_linked=False, default_value=val)

        sockets = [socket("Emission Strength", 1.), socket("Coat Weight", 0.), socket("IOR", 1.5)]
        shader = Obj(bl_idname="ShaderNodeBsdfPrincipled", parent=None, inputs=sockets,
                     distribution="MULTI_GGX", subsurface_method="RANDOM_WALK")
        out = Obj(bl_idname="ShaderNodeOutputMaterial", parent=None, inputs=[], target="ALL")
        link = Obj(is_valid=True, is_muted=False)
        tree = Obj(library=None, override_library=None, links=[link])
        mat = Obj(node_tree=tree, override_library=None, diffuse_color=[.8,.8,.8,1.], roughness=.4,
                  metallic=0., use_backface_culling=False, displacement_method="BUMP")
        clean = sign(mat, shader, out)
        self.assertRegex(clean, r"^[0-9a-f]{64}$")
        for s in sockets:
            val = s.default_value
            s.default_value += .125
            self.assertNotEqual(sign(mat, shader, out), clean)
            s.default_value = val
        for obj, field, new in ((tree, "library", object()), (mat, "use_backface_culling", True),
                                (mat, "displacement_method", "BOTH"), (link, "is_muted", True),
                                (out, "target", "CYCLES"), (shader, "distribution", "GGX")):
            prev = getattr(obj, field)
            setattr(obj, field, new)
            self.assertNotEqual(sign(mat, shader, out), clean)
            setattr(obj, field, prev)
        shader.label = "Layout note"  # presentation-only, not a surface change
        self.assertEqual(sign(mat, shader, out), clean)
