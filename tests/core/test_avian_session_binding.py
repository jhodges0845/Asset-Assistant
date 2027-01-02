# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure session state and path gate tests, no actual binary or engine launch."""
import unittest
import sys
from types import SimpleNamespace
from pathlib import Path, PureWindowsPath
from unittest.mock import patch
from blender_adapter import precision_avian_grid_host as host

class SessionBindingTests(unittest.TestCase):
    def setUp(self):
        host.disable_session()
        self.addCleanup(host.disable_session)

    def test_absolute_candidate_only(self):
        self.assertEqual(host._selected_local_executable("C:/Games/Godot.exe"),PureWindowsPath("C:/Games/Godot.exe"))
        for bad in (None,"","relative.exe","C:relative.exe","\\\\server\\share\\Godot.exe","C:/a/../b.exe","C:/a/./b.exe","C:/a//b.exe","C:/a /b.exe","C:/a/b.exe:stream","C:/a/b.exe ","C:/a/b.cmd","C:/a/?.exe"):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):
                host._selected_local_executable(bad)

    def test_unsupported_never_calls_binder(self):
        with patch.object(host,"_supported_host",return_value=False),patch.object(host,"_build_session_binding") as build:
            self.assertFalse(host.can_enable())
            self.assertFalse(host.available())
            with self.assertRaises(RuntimeError):host.enable_session("C:/Godot.exe")
            build.assert_not_called()
            self.assertIsNone(host._INSTALLED_HOST)

    def test_explicit_enable_failure_then_clear(self):
        # A fake building function exercises only state transitions, not
        # authority or runtime validation. No export call is permitted.
        candidate=host.InstalledAvianHost(object(),Path("engine"),Path("scratch"))
        with patch.object(host,"_supported_host",return_value=True),patch.object(host,"_build_session_binding",side_effect=RuntimeError("invalid runtime")):
            self.assertTrue(host.can_enable())
            with self.assertRaises(RuntimeError):host.enable_session("invalid")
            self.assertIsNone(host._INSTALLED_HOST)
        with patch.object(host,"_supported_host",return_value=True),patch.object(host,"_build_session_binding",return_value=candidate) as build,patch.object(host,"_export") as export:
            host.enable_session("C:/Godot.exe")
            self.assertTrue(host.available())
            self.assertFalse(host.can_enable())
            build.assert_called_once_with("C:/Godot.exe")
            export.assert_not_called()
            with self.assertRaises(RuntimeError):host.enable_session("C:/Other.exe")
            self.assertIs(host._INSTALLED_HOST,candidate)
            host.disable_session()
            self.assertIsNone(host._INSTALLED_HOST)
            export.assert_not_called()

    def test_revised_default_requires_exact_session_registry(self):
        from object_core import precision_companion_dispatch as dispatch, precision_fixture_registry as registry
        from object_core import precision_avian_grid_contract as grid
        data=(host.DATA_HOME/"registry.json").read_bytes()
        anchor=registry.TrustAnchor(host.REGISTRY_SHA)
        binding=dispatch._InstalledBinding(data,anchor,host.DATA_HOME/"profiles",frozenset({dispatch.CompanionBackend.AVIAN_SOURCE_GRID}))
        with patch.object(host,"_supported_host",return_value=True):
            self.assertFalse(host.revised_default_available())
            host._INSTALLED_HOST=host.InstalledAvianHost(binding,Path("unused"),Path("unused"))
            self.assertTrue(host.revised_default_available())
            doc=grid.json_exact(data);doc["profiles"].pop(grid.WALK_V2_DEFAULT_PROFILE)
            legacy=grid.canonical(doc)
            oldbinding=dispatch._InstalledBinding(legacy,registry.TrustAnchor(grid.sha(legacy)),host.DATA_HOME/"profiles",binding.enabled_backends)
            host._INSTALLED_HOST=host.InstalledAvianHost(oldbinding,Path("unused"),Path("unused"))
            self.assertFalse(host.revised_default_available())

    def test_busy_session_cannot_clear_and_fails_closed(self):
        with patch.object(host,"_ACTIVE",True),patch.object(host,"_supported_host",return_value=True),patch.object(host,"_build_session_binding") as build:
            self.assertFalse(host.available())
            with self.assertRaises(RuntimeError):host.disable_session()
            with self.assertRaises(RuntimeError):host.enable_session("C:/Godot.exe")
            build.assert_not_called()

    def test_scratch_budget_exact_boundary_and_utf16(self):
        base=host._scratch_path_budget(PureWindowsPath("C:/a"))
        leaf="a"*(1+host.MAX_OWNED_PATH_UTF16-base)
        self.assertEqual(host._scratch_path_budget(PureWindowsPath("C:/"+leaf)),host.MAX_OWNED_PATH_UTF16)
        with self.assertRaisesRegex(RuntimeError,"shorter local Blender temporary"):
            host._scratch_path_budget(PureWindowsPath("C:/"+leaf+"a"))
        # One non-BMP code point uses two Windows UTF-16 units.
        with self.assertRaisesRegex(RuntimeError,"shorter local Blender temporary"):
            host._scratch_path_budget(PureWindowsPath("C:/"+leaf[:-1]+"\U0001f600"))
        self.assertEqual(host._scratch_path_budget(PureWindowsPath("C:/"+leaf[:-2]+"\U0001f600")),host.MAX_OWNED_PATH_UTF16)

    def test_scratch_budget_fixed_directory_and_save_suffix(self):
        parent=PureWindowsPath("C:/Temp/Blender")
        work=parent/("precision-scratch-"+"0"*32)/"work"
        lengths={n:len(str(work.joinpath(*n.split("/"))).encode("utf-16-le"))//2 for n in host.DIRS+host.FILES}
        self.assertEqual(host._scratch_path_budget(parent),max([lengths[n]for n in host.DIRS]+[lengths[n]+8 for n in host.FILES]))
        with patch.object(host,"DIRS",("d"*100,)),patch.object(host,"FILES",("f",)):
            self.assertEqual(host._scratch_path_budget(parent),len(str(work/"d").encode("utf-16-le"))//2+99)
        with patch.object(host,"DIRS",("d",)),patch.object(host,"FILES",("f"*100,)):
            self.assertEqual(host._scratch_path_budget(parent),len(str(work/"f").encode("utf-16-le"))//2+99+8)
        for bad in ("relative",r"C:relative",r"\\server\share\Temp",r"C:\a\..\b",r"C:\a \b",r"C:\a:b"):
            with self.subTest(bad=bad),self.assertRaisesRegex(RuntimeError,"shorter local Blender temporary"):
                host._scratch_path_budget(bad)

    def test_long_scratch_refuses_before_binding_io_or_export(self):
        long_path="C:\\"+"a"*250
        fake_bpy=SimpleNamespace(app=SimpleNamespace(tempdir=long_path))
        with patch.dict(sys.modules,{"bpy":fake_bpy}),patch.object(host,"_supported_host",return_value=True),patch.object(host,"_core") as core:
            with self.assertRaisesRegex(RuntimeError,"shorter local Blender temporary"):
                host.enable_session("C:/Godot.exe")
            self.assertIsNone(host._INSTALLED_HOST)
            core.assert_not_called()
            candidate=host.InstalledAvianHost(object(),Path("unused"),Path(long_path))
            with self.assertRaisesRegex(RuntimeError,"shorter local Blender temporary"):
                host._export(candidate,None,None,Path("unused"))
            core.assert_not_called()
            self.assertIsNone(host._INSTALLED_HOST)
