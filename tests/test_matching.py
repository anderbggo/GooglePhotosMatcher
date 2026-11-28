import sys
import csv
import hashlib
import json
import os
import subprocess
import tempfile
import threading
import unittest
import zipfile
from collections import defaultdict
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import piexif
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "files"))

from exiftool_runner import get_exiftool_path
from matching import AmbiguousMatchError, EDITED_SUFFIXES, MediaMatcher, searchMedia
from metadata import get_content_identifier, set_image_metadata, set_photo_metadata, set_video_metadata, setWindowsTime
from main import mainProcess
from build import EXIFTOOL_VERSION, ROOT, build_command, prepare_exiftool


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def files(self, *names):
        for name in names:
            (self.root / name).touch()

    def match(self, title, moved=()):
        return searchMedia(str(self.root), title, moved, "", "editado")

    def test_exact_name_wins_over_numbered_duplicate(self):
        self.files("photo.jpg", "photo(1).jpg")
        self.assertEqual(self.match("photo.jpg"), (None, "photo.jpg"))

    def test_literal_filename_with_valid_special_characters(self):
        self.files("100% holiday.jpg", "100 holiday.jpg")
        self.assertEqual(self.match("100% holiday.jpg"), (None, "100% holiday.jpg"))

    def test_processed_file_is_not_reused(self):
        self.files("photo.jpg")
        self.assertEqual(self.match("photo.jpg", ["photo.jpg"]), (None, None))

    def test_ambiguous_prefix_is_not_guessed(self):
        self.files("holiday-one.jpg", "holiday-two.jpg")
        self.assertEqual(self.match("holiday.jpg"), (None, None))

    def test_unique_prefix_can_match_truncated_title(self):
        prefix = "holiday[1]-" + "x" * 36
        self.files(prefix + "-long-name.jpg")
        self.assertEqual(self.match(prefix + ".jpg"), (None, prefix + "-long-name.jpg"))

    def test_directory_is_not_a_media_file(self):
        (self.root / "photo.jpg").mkdir()
        self.assertEqual(self.match("photo.jpg"), (None, None))

    def test_short_prefix_does_not_match_an_unrelated_file(self):
        self.files("photo-other.jpg")
        self.assertEqual(self.match("photo.jpg"), (None, None))

    def test_numbered_sidecar_selects_the_correct_duplicate(self):
        self.files("photo.jpg", "photo(1).jpg", "photo(2).jpg")
        matcher = MediaMatcher(str(self.root))
        for sidecar in ("photo.jpg(2).json", "photo.jpg.supplemental-metadata(2).json", "photo(2).jpg.json"):
            with self.subTest(sidecar=sidecar):
                self.assertEqual(matcher.match("photo.jpg", sidecar), (None, "photo(2).jpg"))

    def test_missing_numbered_duplicate_does_not_reuse_original(self):
        self.files("photo.jpg")
        for sidecar in ("photo.jpg(2).json", "photo(2).jpg.json", "photo(2).jpg.supplemental-metadata.json"):
            with self.subTest(sidecar=sidecar):
                self.assertEqual(MediaMatcher(str(self.root)).match("photo.jpg", sidecar), (None, None))

    def test_truncated_duplicate_does_not_reuse_unnumbered_file(self):
        self.files("x" * 47 + ".jpg")
        self.assertEqual(MediaMatcher(str(self.root)).match("x" * 60 + ".jpg", "x" * 60 + ".jpg(2).json"), (None, None))

    def test_sidecar_name_resolves_a_truncated_title(self):
        self.files("complete-original-name.jpg")
        self.assertEqual(MediaMatcher(str(self.root)).match("complete", "complete-original-name.jpg.supplemental-metadata.json"), (None, "complete-original-name.jpg"))

    def test_case_insensitive_extensions(self):
        self.files("PHOTO.JPG")
        self.assertEqual(self.match("photo.jpg"), (None, "PHOTO.JPG"))

    def test_unicode_normalization(self):
        self.files("cafe\u0301.jpg")
        self.assertEqual(self.match("caf\u00e9.jpg"), (None, "cafe\u0301.jpg"))

    def test_camera_suffix(self):
        self.files("photo_PORTRAIT.jpg")
        self.assertEqual(self.match("photo.jpg"), (None, "photo_PORTRAIT.jpg"))

    def test_edited_original_pair(self):
        self.files("photo.jpg", "photo-edited.jpg")
        self.assertEqual(self.match("photo.jpg"), ("photo-edited.jpg", "photo.jpg"))

    def test_common_edited_suffixes_need_no_configuration(self):
        for index, suffix in enumerate(EDITED_SUFFIXES):
            with self.subTest(suffix=suffix):
                original = f"photo{index}.jpg"
                edited = f"photo{index}-{suffix}.jpg"
                self.files(original, edited)
                self.assertEqual(MediaMatcher(str(self.root)).match(original), (edited, original))

    def test_numbered_edited_pair(self):
        self.files("photo(2).jpg", "photo-edited(2).jpg")
        self.assertEqual(MediaMatcher(str(self.root)).match("photo.jpg", "photo.jpg(2).json"), ("photo-edited(2).jpg", "photo(2).jpg"))

    def test_ambiguous_truncation_reports_candidates(self):
        prefix = "x" * 47
        self.files(prefix + "-one.jpg", prefix + "-two.jpg")
        with self.assertRaises(AmbiguousMatchError) as result:
            MediaMatcher(str(self.root)).match(prefix + ".jpg")
        self.assertEqual(len(result.exception.candidates), 2)

    def test_truncated_media_name(self):
        self.files("x" * 47 + ".jpg")
        self.assertEqual(self.match("x" * 60 + ".jpg"), (None, "x" * 47 + ".jpg"))

    def test_windows_sanitized_filename(self):
        self.files("photo_name.jpg")
        self.assertEqual(self.match("photo:name.jpg"), (None, "photo_name.jpg"))

    def test_truncated_edited_filename_without_original(self):
        self.files("x" * 47 + "-edited.jpg")
        self.assertEqual(self.match("x" * 60 + ".jpg"), ("x" * 47 + "-edited.jpg", None))

    def test_camera_suffix_before_duplicate_number(self):
        self.files("photo_PORTRAIT(2).jpg")
        self.assertEqual(MediaMatcher(str(self.root)).match("photo.jpg", "photo.jpg(2).json"), (None, "photo_PORTRAIT(2).jpg"))

    def test_truncated_numbered_media_keeps_the_requested_number(self):
        self.files("x" * 47 + "(1).jpg", "x" * 47 + "(2).jpg")
        self.assertEqual(MediaMatcher(str(self.root)).match("x" * 60 + ".jpg", "x" * 60 + ".jpg(2).json"), (None, "x" * 47 + "(2).jpg"))


class ExifToolDiscoveryTests(unittest.TestCase):
    def test_bundled_exiftool_is_found_in_extracted_resources(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "vendor" / "exiftool" / "exiftool.exe"
            path.parent.mkdir(parents=True)
            path.touch()
            path.chmod(0o755)
            with patch.object(sys, "_MEIPASS", folder, create=True), patch.object(sys, "frozen", True, create=True), patch("exiftool_runner.platform.system", return_value="Windows"), patch("exiftool_runner.shutil.which", return_value="other-exiftool"):
                self.assertEqual(get_exiftool_path(), str(path))

    def test_explicit_path_can_override_bundled_exiftool(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "custom-exiftool.exe"
            path.touch()
            path.chmod(0o755)
            with patch.object(sys, "_MEIPASS", folder, create=True):
                self.assertEqual(get_exiftool_path(str(path)), str(path))

    def test_path_installation_remains_a_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(sys, "_MEIPASS", folder, create=True), patch("exiftool_runner.shutil.which", return_value="installed-exiftool"):
                self.assertEqual(get_exiftool_path(), "installed-exiftool")


class BuildTests(unittest.TestCase):
    def test_archive_checksum_is_required_before_extraction(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "untrusted.zip"
            archive.write_bytes(b"untrusted archive")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                prepare_exiftool(archive, Path(folder) / "extracted")
            self.assertFalse((Path(folder) / "extracted").exists())

    def test_archive_cannot_escape_extraction_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as stream:
                stream.writestr("../outside.txt", "not allowed")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch("build.EXIFTOOL_SHA256", digest):
                with self.assertRaisesRegex(ValueError, "Unsafe path"):
                    prepare_exiftool(archive, Path(folder) / "extracted")
            self.assertFalse((Path(folder) / "outside.txt").exists())

    def test_complete_distribution_keeps_runtime_and_licenses(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "fixture.zip"
            prefix = f"exiftool-{EXIFTOOL_VERSION}_64/"
            required = ("exiftool(-k).exe", "exiftool_files/perl.exe", "exiftool_files/exiftool.pl", "exiftool_files/LICENSE", "exiftool_files/Licenses_Strawberry_Perl.zip", "README.txt")
            with zipfile.ZipFile(archive, "w") as stream:
                for filename in required:
                    stream.writestr(prefix + filename, "fixture")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch("build.EXIFTOOL_SHA256", digest):
                package = prepare_exiftool(archive, Path(folder) / "extracted")
            self.assertTrue((package / "exiftool.exe").is_file())
            self.assertTrue((package / "exiftool_files" / "LICENSE").is_file())
            self.assertTrue((package / "exiftool_files" / "perl.exe").is_file())

    def test_build_includes_entire_distribution_without_replacing_root_exe(self):
        package = Path("verified-exiftool")
        command = build_command(package, Path("version-info.txt"))
        self.assertIn(f"{package};vendor/exiftool", command)
        self.assertEqual(command[command.index("--distpath") + 1], str(ROOT / "dist"))
        self.assertIn("--noupx", command)
        self.assertEqual(command[command.index("--version-file") + 1], "version-info.txt")

    def test_version_file_uses_the_app_version(self):
        from build import app_version, write_version_file
        from window import APP_VERSION

        self.assertEqual(app_version(), APP_VERSION)
        with tempfile.TemporaryDirectory() as folder:
            content = write_version_file(Path(folder) / "version.txt", "3.3").read_text(encoding="utf-8")
        self.assertIn("filevers=(3, 3, 0, 0)", content)
        self.assertIn("StringStruct('ProductName', 'Google Photos Matcher')", content)
        self.assertIn("StringStruct('FileVersion', '3.3')", content)

    def test_bundle_check_does_not_accept_missing_internal_component(self):
        from window import _check_bundled_exiftool

        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "check.json"
            with patch("window.get_exiftool_path", return_value=None):
                self.assertFalse(_check_bundled_exiftool(report))
            self.assertFalse(json.loads(report.read_text(encoding="utf-8"))["ok"])


class PreferenceTests(unittest.TestCase):
    def test_system_defaults_follow_dark_mode_and_spanish(self):
        from preferences import resolve_preferences

        with patch("preferences.system_theme", return_value="dark"), patch("preferences.system_language", return_value="es"):
            self.assertEqual(resolve_preferences({}), ("dark", "es"))

    def test_manual_choices_override_system_defaults(self):
        from preferences import resolve_preferences

        with patch("preferences.system_theme", return_value="dark"), patch("preferences.system_language", return_value="es"):
            self.assertEqual(resolve_preferences({"theme": "light", "language": "en"}), ("light", "en"))

    def test_preferences_are_persisted_and_corrupt_files_are_safe(self):
        from preferences import load_preferences, save_preferences

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "preferences.json"
            self.assertEqual(load_preferences(path), {"theme": "system", "language": "system"})
            save_preferences({"theme": "dark", "language": "es"}, path)
            self.assertEqual(load_preferences(path), {"theme": "dark", "language": "es"})
            path.write_text("{", encoding="utf-8")
            self.assertEqual(load_preferences(path), {"theme": "system", "language": "system"})

    def test_translation_keys_match_and_filenames_are_preserved(self):
        from translations import TEXT, localize_message

        self.assertEqual(set(TEXT["en"]), set(TEXT["es"]))
        self.assertEqual(localize_message("RESTORED: Photos/ERROR-photo.jpg", "es"), "RESTAURADO: Photos/ERROR-photo.jpg")
        self.assertEqual(localize_message("ERROR: photo.jpg | Missing photo timestamp", "es"), "ERROR: photo.jpg | Falta la fecha de la foto")
        self.assertEqual(localize_message("ERROR: Scanning: photo.jpg | Missing photo timestamp", "es"), "ERROR: Scanning: photo.jpg | Falta la fecha de la foto")

    def test_v31_warnings_describe_output_locations_and_force_report(self):
        from translations import text

        for language in ("en", "es"):
            with self.subTest(language=language):
                backup = text(language, "backup_message")
                for value in ("MatchedMedia", "EditedRaw", "photo(1).jpg"):
                    self.assertIn(value, backup)
                forced = text(language, "force_message")
                for value in ("MatchedMedia/ForcedMatches", "EditedRaw/ForcedMatches", "Live Photos", "CSV"):
                    self.assertIn(value, forced)

    def test_windows_defaults_read_application_theme_and_ui_language(self):
        from preferences import system_language, system_theme

        registry = SimpleNamespace(HKEY_CURRENT_USER=1, OpenKey=MagicMock(), QueryValueEx=MagicMock(return_value=(0, 0)))
        api = SimpleNamespace(kernel32=SimpleNamespace(GetUserDefaultUILanguage=MagicMock(return_value=0x0C0A)))
        with patch("preferences.platform.system", return_value="Windows"), patch.dict(sys.modules, {"winreg": registry}), patch("preferences.ctypes.windll", api, create=True):
            self.assertEqual(system_theme(), "dark")
            self.assertEqual(system_language(), "es")
            registry.QueryValueEx.return_value = (1, 0)
            api.kernel32.GetUserDefaultUILanguage.return_value = 0x0409
            self.assertEqual(system_theme(), "light")
            self.assertEqual(system_language(), "en")

    def test_spanish_number_format(self):
        from translations import format_number

        self.assertEqual(format_number(1248, "es"), "1.248")
        self.assertEqual(format_number(1248, "en"), "1,248")

    def test_spanish_ui_localizes_status_logs_and_counters(self):
        import window as ui

        instance = MagicMock()
        instance.gpm_language = "es"
        widgets = {key: MagicMock() for key in ("-MATCHED-", "-ERRORS-", "-UNMATCHED-", "-PROGRESS_LABEL-", "-LOG-", "Results", "Report", "Match", "Preview", "Force", "Cancel", "-IN2-", "-BROWSE_FOLDER-", "-PROGRESS_BAR-")}
        instance.__getitem__.side_effect = widgets.__getitem__
        summary = {"restored": 1248}
        instance.read.side_effect = [("-LOG-", {"-LOG-": "RESTORED: photo.jpg"}), ("-UPDATE_SUMMARY-", {"-UPDATE_SUMMARY-": summary}), ("-UPDATE_DONE-", {}), (ui.sg.WIN_CLOSED, {})]
        with patch("window.build_window", return_value=instance):
            ui.run_app()
        widgets["-MATCHED-"].update.assert_called_once_with("1.248")
        widgets["-LOG-"].print.assert_called_once_with("RESTAURADO: photo.jpg")
        widgets["-PROGRESS_LABEL-"].update.assert_called_with("Restauraci\u00f3n completada", text_color=ui.PALETTE["success"])

    def test_selector_events_save_canonical_choices(self):
        import window as ui

        instance = MagicMock()
        instance.gpm_language = "en"
        instance.gpm_preferences = {"theme": "system", "language": "system"}
        instance.read.side_effect = [("-THEME-", {"-THEME-": "Dark"}), ("-LANGUAGE-", {"-LANGUAGE-": "Espa\u00f1ol"}), (ui.sg.WIN_CLOSED, {})]

        def apply(window, values, persist=False):
            window.gpm_preferences = values

        with patch("window.build_window", return_value=instance), patch("window._apply_preferences", side_effect=apply) as preferences:
            ui.run_app()
        self.assertEqual(preferences.call_args_list, [
            call(instance, {"theme": "dark", "language": "system"}, persist=True),
            call(instance, {"theme": "dark", "language": "es"}, persist=True),
        ])


class V3InterfaceTests(unittest.TestCase):
    def test_palette_text_and_button_contrast(self):
        from preferences import PALETTES

        def luminance(color):
            channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
            linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
            return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

        for theme, palette in PALETTES.items():
            for foreground, background in (("text", "panel"), ("muted", "input_bg"), ("on_accent", "accent"), ("on_accent", "accent_soft"), ("support_text", "support_bg"), ("danger", "input_bg"), ("warning", "input_bg")):
                with self.subTest(theme=theme, foreground=foreground, background=background):
                    darker, lighter = sorted((luminance(palette[foreground]), luminance(palette[background])))
                    self.assertGreaterEqual((lighter + 0.05) / (darker + 0.05), 4.5)

    def test_summary_uses_grouped_numeric_counters(self):
        import window as ui

        instance = MagicMock()
        widgets = {key: MagicMock() for key in ("-MATCHED-", "-ERRORS-", "-UNMATCHED-", "Results", "Report")}
        instance.__getitem__.side_effect = widgets.__getitem__
        instance.read.side_effect = [("-UPDATE_SUMMARY-", {"-UPDATE_SUMMARY-": {"restored": 1248, "already_restored": 36, "error": 2, "unmatched": 4}}), (ui.sg.WIN_CLOSED, {})]
        with patch("window.build_window", return_value=instance):
            ui.run_app()
        for key, value in (("-MATCHED-", "1,284"), ("-ERRORS-", "2"), ("-UNMATCHED-", "4")):
            widgets[key].update.assert_called_once_with(value)

    def test_live_counts_update_before_final_summary(self):
        import window as ui

        instance = MagicMock()
        instance.gpm_language = "es"
        widgets = {key: MagicMock() for key in ("-MATCHED-", "-ERRORS-", "-UNMATCHED-")}
        instance.__getitem__.side_effect = widgets.__getitem__
        first = {"restored": 1, "error": 0, "unmatched": 2}
        second = {"restored": 1248, "error": 3, "unmatched": 1}
        instance.read.side_effect = [("-UPDATE_COUNTS-", {"-UPDATE_COUNTS-": first}), ("-UPDATE_COUNTS-", {"-UPDATE_COUNTS-": second}), (ui.sg.WIN_CLOSED, {})]
        with patch("window.build_window", return_value=instance):
            ui.run_app()
        self.assertEqual(widgets["-MATCHED-"].update.call_args_list, [call("1"), call("1.248")])
        self.assertEqual(widgets["-ERRORS-"].update.call_args_list, [call("0"), call("3")])
        self.assertEqual(widgets["-UNMATCHED-"].update.call_args_list, [call("2"), call("1")])
        self.assertEqual(instance.gpm_summary, second)

    def test_primary_button_has_a_clear_busy_state(self):
        from window import PALETTE, _set_busy

        instance = MagicMock()
        widgets = {key: MagicMock() for key in ("Preview", "Match", "Force", "-IN2-", "-BROWSE_FOLDER-", "Cancel")}
        instance.__getitem__.side_effect = widgets.__getitem__
        _set_busy(instance, True)
        widgets["Match"].update.assert_any_call(button_color=(PALETTE["muted"], PALETTE["panel_alt"]))
        _set_busy(instance, False)
        widgets["Match"].update.assert_any_call(button_color=(PALETTE["on_accent"], PALETTE["accent"]))

    def test_feedback_reinstallation_removes_previous_bindings(self):
        from window import _install_button_feedback

        instance = MagicMock()
        keys = ("Match", "Preview", "Force", "Cancel", "Results", "Report", "About", "Support", "-BROWSE_FOLDER-")
        widgets = {key: MagicMock() for key in keys}
        instance.__getitem__.side_effect = widgets.__getitem__
        for key, element in widgets.items():
            element.Widget.cget.return_value = "normal"
            element.Widget.bind.return_value = f"handler-{key}"
        _install_button_feedback(instance)
        _install_button_feedback(instance)
        self.assertEqual(len(instance.gpm_button_bindings), 54)
        for element in widgets.values():
            self.assertEqual(element.Widget.unbind.call_count, 6)


class LogAutoscrollTests(unittest.TestCase):
    def test_set_autoscroll_toggles_flag_and_places_button(self):
        from window import _set_autoscroll

        instance = MagicMock()
        button = MagicMock()
        instance.gpm_scroll_bottom_button = button

        _set_autoscroll(instance, False)
        self.assertFalse(instance.gpm_autoscroll)
        button.place.assert_called_once_with(relx=1.0, rely=1.0, x=-14, y=-14, anchor="se")
        button.lift.assert_called_once()

        button.reset_mock()
        _set_autoscroll(instance, True)
        self.assertTrue(instance.gpm_autoscroll)
        button.place_forget.assert_called_once()

    def test_scroll_to_bottom_calls_see_end(self):
        import tkinter
        from window import _scroll_to_bottom

        instance = MagicMock()
        button = MagicMock()
        instance.gpm_scroll_bottom_button = button
        log_mock = MagicMock()
        instance.__getitem__.return_value = log_mock

        _scroll_to_bottom(instance)
        self.assertTrue(instance.gpm_autoscroll)
        button.place_forget.assert_called_once()
        log_mock.Widget.see.assert_called_once_with(tkinter.END)

    def test_append_log_respects_autoscroll_state(self):
        from collections import deque
        from preferences import PALETTES
        from window import _append_log

        instance = MagicMock()
        instance.gpm_log = deque()
        instance.gpm_palette = PALETTES["dark"]
        instance.gpm_language = "en"
        log_mock = MagicMock()
        instance.__getitem__.return_value = log_mock

        instance.gpm_autoscroll = False
        _append_log(instance, "RESTORED: vacation.jpg")
        self.assertFalse(log_mock.print.call_args.kwargs["autoscroll"])

        instance.gpm_autoscroll = True
        _append_log(instance, "RESTORED: vacation.jpg")
        self.assertTrue(log_mock.print.call_args.kwargs["autoscroll"])

    def test_scroll_bottom_event_dispatches_scroll_to_bottom(self):
        import window as ui

        instance = MagicMock()
        instance.read.side_effect = [("-SCROLL_BOTTOM-", {}), (ui.sg.WIN_CLOSED, {})]
        with patch("window.build_window", return_value=instance), patch("window._scroll_to_bottom") as scroll:
            ui.run_app()
        scroll.assert_called_once_with(instance)


class AutomaticExifToolUITests(unittest.TestCase):
    def test_force_appears_only_after_a_normal_run_with_failures(self):
        import window as ui

        cases = (
            ("Match", {"restored": 3}, False),
            ("Match", {"restored": 3, "unmatched": 1}, True),
            ("Match", {"error": 1, "cancelled": True}, False),
            ("Preview", {"error": 1, "dry_run": True}, False),
        )
        with tempfile.TemporaryDirectory() as folder:
            for event, summary, visible in cases:
                with self.subTest(event=event, summary=summary):
                    instance = MagicMock()
                    widgets = defaultdict(MagicMock)
                    instance.__getitem__.side_effect = widgets.__getitem__
                    instance.read.side_effect = [(event, {"-IN2-": folder}), ("-UPDATE_SUMMARY-", {"-UPDATE_SUMMARY-": summary}), ("-UPDATE_DONE-", {"-UPDATE_DONE-": (0, 0)}), (ui.sg.WIN_CLOSED, {})]
                    with patch("window.build_window", return_value=instance), patch("window._confirm_backup", return_value=True), patch("window.threading.Thread") as worker:
                        worker.return_value.is_alive.return_value = False
                        ui.run_app()
                    self.assertEqual(widgets["Force"].update.call_args_list[-1], call(visible=visible))

    def test_preview_and_restore_do_not_require_a_manual_exiftool_path(self):
        import window as ui

        with tempfile.TemporaryDirectory() as folder:
            for event in ("Preview", "Match"):
                with self.subTest(event=event):
                    instance = MagicMock()
                    instance.read.side_effect = [(event, {"-IN2-": folder}), (ui.sg.WIN_CLOSED, {})]
                    with patch("window.build_window", return_value=instance), patch("window._confirm_backup", return_value=True) as confirm, patch("window.threading.Thread") as worker:
                        worker.return_value.is_alive.return_value = False
                        ui.run_app()
                    if event == "Match":
                        confirm.assert_called_once_with(instance, Path(folder))
                    else:
                        confirm.assert_not_called()
                    self.assertEqual(worker.call_args.kwargs["args"], (folder, instance, ""))
                    self.assertEqual(worker.call_args.kwargs["kwargs"]["dry_run"], event == "Preview")
                    accessed = [arguments.args[0] for arguments in instance.__getitem__.call_args_list]
                    self.assertNotIn("-EXIFTOOL_PATH-", accessed)
                    self.assertNotIn("-BROWSE_EXIFTOOL-", accessed)
                    worker.return_value.start.assert_called_once()

    def test_extra_recoveries_run_only_in_force_match(self):
        import window as ui

        with tempfile.TemporaryDirectory() as folder:
            instance = MagicMock()
            widgets = defaultdict(MagicMock)
            instance.__getitem__.side_effect = widgets.__getitem__
            instance.read.side_effect = [("Match", {"-IN2-": folder}), ("-UPDATE_SUMMARY-", {"-UPDATE_SUMMARY-": {"error": 1}}), ("-UPDATE_DONE-", {"-UPDATE_DONE-": (0, 1)}), ("Force", {"-IN2-": folder}), (ui.sg.WIN_CLOSED, {})]
            with patch("window.build_window", return_value=instance), patch("window._confirm_backup", return_value=True), patch("window.threading.Thread") as worker:
                worker.return_value.is_alive.return_value = False
                ui.run_app()
            match_options, force_options = (arguments.kwargs["kwargs"] for arguments in worker.call_args_list)
            self.assertFalse(match_options["self_heal"])
            self.assertNotIn("force", match_options)
            self.assertIsNone(match_options["concurrency"])
            self.assertTrue(force_options["self_heal"])
            self.assertTrue(force_options["force"])

    def test_merge_option_needs_takeout_parts_and_a_confirmed_dialog(self):
        import window as ui

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for case, parts, dialog, expected in (("no parts", (), None, False), ("cancelled", ("Takeout", "Takeout 2"), (False, ""), False), ("confirmed", ("Takeout", "Takeout 2"), (True, "Merged"), None)):
                with self.subTest(case=case):
                    for part in parts:
                        (root / part / "Google Photos").mkdir(parents=True, exist_ok=True)
                    instance = MagicMock()
                    widgets = defaultdict(MagicMock)
                    instance.__getitem__.side_effect = widgets.__getitem__
                    instance.read.side_effect = [("-MERGE_TAKEOUTS-", {"-MERGE_TAKEOUTS-": True, "-IN2-": folder}), (ui.sg.WIN_CLOSED, {})]
                    with patch("window.build_window", return_value=instance), patch("window._prompt_multipart_dialog", return_value=dialog) as prompt, patch("window._append_log"):
                        ui.run_app()
                    self.assertEqual(prompt.called, dialog is not None)
                    if expected is False:
                        widgets["-MERGE_TAKEOUTS-"].update.assert_called_with(False)
                    else:
                        widgets["-MERGE_TAKEOUTS-"].update.assert_not_called()
                        widgets["-IN2-"].update.assert_called_with(str(root.resolve()))
                        self.assertEqual(instance.gpm_custom_consolidated_name, "Merged")

    def test_advanced_options_label_counts_active_settings(self):
        from window import _advanced_label
        self.assertEqual(_advanced_label("en", 0, False), "\u25b8 Advanced options")
        self.assertEqual(_advanced_label("es", 2, True), "\u25be Opciones avanzadas \u00b7 activas: 2")

    def test_cancelled_backup_warning_never_starts_processing(self):
        import window as ui

        with tempfile.TemporaryDirectory() as folder:
            instance = MagicMock()
            instance.read.side_effect = [("Match", {"-IN2-": folder}), (ui.sg.WIN_CLOSED, {})]
            with patch("window.build_window", return_value=instance), patch("window._confirm_backup", return_value=False), patch("window.threading.Thread") as worker:
                ui.run_app()
            worker.assert_not_called()

    def test_backup_dialog_requires_explicit_continue(self):
        import window as ui

        for event in ("Cancel", ui.sg.WIN_CLOSED, "Match"):
            with self.subTest(event=event):
                dialog = MagicMock()
                dialog.read.return_value = (event, {})
                with patch("window._build_backup_dialog", return_value=dialog):
                    self.assertEqual(ui._confirm_backup(MagicMock(), Path("folder")), event == "Match")
                dialog.close.assert_called_once()


class LinkButtonTests(unittest.TestCase):
    def test_about_and_support_open_requested_urls(self):
        import window as ui

        instance = MagicMock()
        instance.read.side_effect = [("About", {}), ("Support", {}), (ui.sg.WIN_CLOSED, {})]
        with patch("window.build_window", return_value=instance), patch("window.webbrowser.open_new_tab", return_value=True) as browser:
            ui.run_app()
        self.assertEqual(browser.call_args_list, [
            call("https://anderbggo.github.io/gpmatcher"),
            call("https://anderbggo.github.io/contribute"),
        ])
        instance.close.assert_called_once()

    def test_browser_failure_is_reported_without_closing_the_app(self):
        import window as ui

        instance = MagicMock()
        instance.read.side_effect = [("About", {}), (ui.sg.WIN_CLOSED, {})]
        with patch("window.build_window", return_value=instance), patch("window.webbrowser.open_new_tab", side_effect=OSError("Browser unavailable")):
            ui.run_app()
        instance.__getitem__.return_value.print.assert_called_once_with("Could not open browser: Browser unavailable")
        instance.close.assert_called_once()


class PersistentExifToolTests(unittest.TestCase):
    def test_batch_calls_use_the_session_and_close_it(self):
        from exiftool_runner import exiftool_batch, run_exiftool

        result = subprocess.CompletedProcess([], 0, b"metadata", b"")
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.ExifToolSession") as session, patch("exiftool_runner.subprocess.run") as individual:
            session.return_value.execute.return_value = result
            with exiftool_batch():
                self.assertIs(run_exiftool("one.png", ["-j"]), result)
                self.assertIs(run_exiftool("two.png", ["-j"]), result)
            self.assertEqual(session.return_value.execute.call_count, 2)
            session.return_value.close.assert_called_once()
            individual.assert_not_called()

    def test_failed_status_is_not_treated_as_success(self):
        from exiftool_runner import exiftool_batch, run_exiftool

        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.ExifToolSession") as session:
            session.return_value.execute.return_value = subprocess.CompletedProcess([], 1, b"", b"write failed")
            with self.assertRaisesRegex(RuntimeError, "write failed"):
                with exiftool_batch():
                    run_exiftool("one.png", ["-overwrite_original"])
            session.return_value.close.assert_called_once()

    def test_multiline_metadata_uses_safe_individual_call(self):
        from exiftool_runner import exiftool_batch, run_exiftool

        result = subprocess.CompletedProcess([], 0, b"updated", b"")
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.ExifToolSession") as session, patch("exiftool_runner.subprocess.run", return_value=result) as individual:
            with exiftool_batch():
                run_exiftool("photo.png", ["-Description=First line\nSecond line"])
            session.return_value.execute.assert_not_called()
            self.assertIn("-Description=First line\nSecond line", individual.call_args.args[0])

    def test_session_is_lazy_for_jpeg_only_batches(self):
        from exiftool_runner import exiftool_batch

        with patch("exiftool_runner.subprocess.Popen") as start:
            with exiftool_batch():
                pass
            start.assert_not_called()

    def test_timeout_forces_session_shutdown(self):
        import queue
        from exiftool_runner import ExifToolSession

        session = ExifToolSession(timeout=0.01)
        session.process = MagicMock()
        session.output = MagicMock()
        session.output.get.side_effect = queue.Empty
        with patch.object(session, "_start"), patch.object(session, "close") as close:
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                session.execute("exiftool", "photo.png", ["-j"])
        close.assert_called_once_with(force=True)

    def test_unexpected_process_exit_fails_the_operation(self):
        from exiftool_runner import ExifToolSession

        session = ExifToolSession()
        session.process = MagicMock()
        session.output = MagicMock()
        session.output.get.return_value = ("stdout", None)
        with patch.object(session, "_start"), patch.object(session, "close") as close:
            with self.assertRaisesRegex(RuntimeError, "ended before"):
                session.execute("exiftool", "photo.png", ["-j"])
        close.assert_called_once_with(force=True)

    def test_thread_pool_keeps_one_persistent_session_per_worker(self):
        import exiftool_runner

        with patch("exiftool_runner.ExifToolSession") as session_class:
            session_class.side_effect = lambda: MagicMock()
            with exiftool_runner.exiftool_thread_pool(2) as executor:
                used = list(executor.map(lambda _: exiftool_runner._exiftool_state.session, range(20)))
        sessions = {id(session) for session in used}
        self.assertLessEqual(len(sessions), 2)
        self.assertEqual(session_class.call_count, len(sessions))
        for session in used:
            session.close.assert_called_once_with()


class MetadataTests(unittest.TestCase):
    def test_missing_exiftool_is_an_error(self):
        with patch("exiftool_runner.get_exiftool_path", return_value=None):
            with self.assertRaises(FileNotFoundError):
                set_video_metadata("video.mov", 0, 0, 0, 1000000000)

    def test_exiftool_failure_is_an_error(self):
        result = SimpleNamespace(returncode=1, stderr=b"write denied", stdout=b"")
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.subprocess.run", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "write denied"):
                set_video_metadata("video.mov", 0, 0, 0, 1000000000)

    def test_exiftool_timeout_is_an_error(self):
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.subprocess.run", side_effect=subprocess.TimeoutExpired("exiftool", 60)):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                set_video_metadata("video.mov", 0, 0, 0, 1000000000)

    def test_video_identifier_is_read_from_keys(self):
        result = SimpleNamespace(returncode=0, stderr=b"", stdout=json.dumps([{"Keys:ContentIdentifier": "live-id"}]).encode())
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.subprocess.run", return_value=result):
            self.assertEqual(get_content_identifier("video.mov"), "live-id")

    def test_conflicting_identifiers_are_rejected(self):
        result = SimpleNamespace(returncode=0, stderr=b"", stdout=json.dumps([{"Apple:ContentIdentifier": "one", "Keys:ContentIdentifier": "two"}]).encode())
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.subprocess.run", return_value=result):
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                get_content_identifier("video.mov")

    def test_exiftool_altitude_reference_is_written_as_a_number(self):
        result = SimpleNamespace(returncode=0, stderr=b"", stdout=b"1 image files updated")
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.subprocess.run", return_value=result) as runner:
            set_image_metadata("photo.png", 41, -3, -12, 1000000000)
            self.assertIn("-EXIF:GPSAltitudeRef#=1", runner.call_args.args[0])
            set_video_metadata("video.mov", 41, -3, -12, 1000000000)
            self.assertIn("-GPSAltitudeRef#=1", runner.call_args.args[0])
            self.assertIn("-Keys:GPSCoordinates=+41.000000000-003.000000000-12.000/", runner.call_args.args[0])

    def test_partial_exiftool_write_is_not_a_success(self):
        result = SimpleNamespace(returncode=0, stderr=b"Warning: Error converting value for Keys:GPSCoordinates", stdout=b"1 image files updated")
        with patch("exiftool_runner.get_exiftool_path", return_value="exiftool"), patch("exiftool_runner.subprocess.run", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "could not write"):
                set_video_metadata("video.mov", 41, -3, -12, 1000000000)

    def test_jpeg_metadata_and_existing_tags_are_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "photo.jpg")
            Image.new("RGB", (16, 16), "red").save(path)
            exif = {"0th": {piexif.ImageIFD.Make: b"Existing camera"}, "Exif": {}, "GPS": {piexif.GPSIFD.GPSMapDatum: b"WGS-84"}}
            piexif.insert(piexif.dump(exif), path)
            set_photo_metadata(path, 0, -3.5, -12, 1000000000, "Description")
            written = piexif.load(path)
            self.assertEqual(written["0th"][piexif.ImageIFD.Make], b"Existing camera")
            self.assertEqual(written["GPS"][piexif.GPSIFD.GPSMapDatum], b"WGS-84")
            self.assertEqual(written["GPS"][piexif.GPSIFD.GPSLatitudeRef], b"N")
            self.assertEqual(written["GPS"][piexif.GPSIFD.GPSLongitudeRef], b"W")
            self.assertEqual(written["GPS"][piexif.GPSIFD.GPSAltitudeRef], 1)
            self.assertIn(piexif.ExifIFD.DateTimeOriginal, written["Exif"])
            original_time = written["Exif"][piexif.ExifIFD.DateTimeOriginal].decode()
            offset = written["Exif"][piexif.ExifIFD.OffsetTimeOriginal].decode()
            self.assertEqual(datetime.strptime(original_time + offset, "%Y:%m:%d %H:%M:%S%z").timestamp(), 1000000000)

    def test_file_timestamp_uses_the_original_epoch(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "photo.jpg")
            Path(path).touch()
            with patch("metadata.setctime", None):
                setWindowsTime(path, 1000000000.25)
            self.assertAlmostEqual(os.path.getmtime(path), 1000000000.25, places=3)


class RecordingWindow:
    def __init__(self):
        self.events = []

    def write_event_value(self, event, value):
        self.events.append((event, value))


class ProcessingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.window = RecordingWindow()

    def photo(self, name="photo.jpg"):
        path = self.root / name
        Image.new("RGB", (16, 16), "red").save(path)
        return path

    def sidecar(self, name="photo.jpg.json", title="photo.jpg", timestamp=1000000000, **fields):
        path = self.root / name
        path.write_text(json.dumps({"title": title, "photoTakenTime": {"timestamp": str(timestamp)}, **fields}), encoding="utf-8")
        return path

    def run_process(self, **options):
        return mainProcess(str(self.root), self.window, "", **options)

    def test_report_contains_only_errors_and_their_causes(self):
        from main import _report

        records = [
            {"json": "good.jpg.json", "media": "good.jpg", "status": "restored", "details": ""},
            {"json": "preview.jpg.json", "media": "preview.jpg", "status": "preview", "details": ""},
            {"json": "duplicate.json", "media": "good.jpg", "status": "skipped", "details": "Duplicate JSON"},
            {"json": "", "media": "orphan.jpg", "status": "unmatched", "details": "No JSON"},
            {"json": "bad.jpg.json", "media": "bad.jpg", "status": "error", "rule": "JSON title", "details": "Metadata write failed"},
        ]
        report = _report(self.root, records)
        with Path(report).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(reader.fieldnames, ["json", "media", "details"])
            self.assertEqual(list(reader), [{"json": "bad.jpg.json", "media": "bad.jpg", "details": "Metadata write failed"}])

    def test_error_only_report_does_not_change_summary_counts(self):
        self.photo()
        self.sidecar()
        self.photo("orphan.jpg")
        (self.root / "broken.json").write_text("{", encoding="utf-8")
        summary = self.run_process()
        self.assertEqual(summary["restored"], 1)
        self.assertEqual(summary["error"], 1)
        self.assertEqual(summary["unmatched"], 1)
        with Path(summary["report"]).open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["json"], "broken.json")
        self.assertTrue(rows[0]["details"])

    def test_successful_run_produces_report_without_error_rows(self):
        self.photo()
        self.sidecar()
        summary = self.run_process()
        with Path(summary["report"]).open(encoding="utf-8-sig", newline="") as stream:
            self.assertEqual(list(csv.DictReader(stream)), [])
        self.assertEqual(summary["restored"], 1)

    def test_live_counts_arrive_between_restorations(self):
        self.photo()
        self.sidecar()
        self.photo("second.jpg")
        self.sidecar("second.jpg.json", "second.jpg")
        from main import _restore
        observed = []

        def restore(*arguments):
            snapshots = [value for event, value in self.window.events if event == "-UPDATE_COUNTS-"]
            observed.append(snapshots[-1].get("restored", 0))
            return _restore(*arguments)

        with patch("main._restore", side_effect=restore):
            summary = self.run_process()
        self.assertEqual(observed, [0, 1])
        snapshots = [value for event, value in self.window.events if event == "-UPDATE_COUNTS-"]
        self.assertEqual([value.get("restored", 0) for value in snapshots], [0, 1, 2])
        self.assertEqual(summary["restored"], 2)
        self.assertIsNot(snapshots[0], snapshots[1])

    def test_preview_counts_update_without_modifying_files(self):
        self.photo()
        self.sidecar()
        self.photo("orphan.jpg")
        summary = self.run_process(dry_run=True)
        snapshots = [value for event, value in self.window.events if event == "-UPDATE_COUNTS-"]
        self.assertEqual(snapshots[0]["unmatched"], 1)
        self.assertEqual(snapshots[-1]["preview"], 1)
        self.assertEqual(summary["unmatched"], snapshots[-1]["unmatched"])
        self.assertTrue((self.root / "photo.jpg").is_file())
        self.assertTrue((self.root / "photo.jpg.json").is_file())
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["orphan.jpg", "photo.jpg", "photo.jpg.json"])
        self.assertFalse(Path(summary["report"]).is_relative_to(self.root))
        self.assertTrue(Path(summary["report"]).is_file())

    def test_live_error_counts_match_final_summary(self):
        self.photo()
        self.sidecar()
        (self.root / "bad.png").write_bytes(b"invalid PNG")
        self.sidecar("bad.png.json", "bad.png")
        from main import _write_metadata

        def write(path, *arguments, **options):
            if path.name == "bad.png":
                raise RuntimeError("Simulated metadata failure")
            return _write_metadata(path, *arguments, **options)

        with patch("main._write_metadata", side_effect=write):
            summary = self.run_process()
        snapshots = [value for event, value in self.window.events if event == "-UPDATE_COUNTS-"]
        self.assertEqual([value.get("error", 0) for value in snapshots], [0, 1, 1])
        for key in ("restored", "error", "unmatched"):
            self.assertEqual(snapshots[-1].get(key, 0), summary.get(key, 0))
        self.assertTrue((self.root / "bad.png.json").is_file())

    def test_cancellation_keeps_completed_live_counts(self):
        self.photo()
        self.sidecar()
        self.photo("second.jpg")
        self.sidecar("second.jpg.json", "second.jpg")
        cancelled = threading.Event()
        record = self.window.write_event_value

        def cancel_after_first(event, value):
            record(event, value)
            if event == "-UPDATE_COUNTS-" and value.get("restored") == 1:
                cancelled.set()

        self.window.write_event_value = cancel_after_first
        summary = self.run_process(cancel_event=cancelled)
        snapshots = [value for event, value in self.window.events if event == "-UPDATE_COUNTS-"]
        self.assertEqual(snapshots[-1]["restored"], 1)
        self.assertEqual(summary["restored"], 1)
        self.assertTrue(summary["cancelled"])
        self.assertTrue((self.root / "second.jpg.json").is_file())

    def test_live_unmatched_count_updates_for_confirmed_companion(self):
        self.photo()
        self.sidecar()
        (self.root / "photo.mov").write_bytes(b"live video")
        with patch("main.get_content_identifier", return_value="same-id"), patch("main.set_image_metadata"), patch("main.set_video_metadata"):
            summary = self.run_process()
        snapshots = [value for event, value in self.window.events if event == "-UPDATE_COUNTS-"]
        self.assertEqual(snapshots[0]["unmatched"], 1)
        self.assertEqual(snapshots[-1]["unmatched"], 0)
        self.assertEqual(summary.get("unmatched", 0), 0)

    def test_restoration_moves_original_and_deletes_matched_json(self):
        source = self.photo()
        sidecar = self.sidecar(description="Restored description")
        with patch("shutil.copy2", side_effect=AssertionError("Media must not be copied")):
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertFalse(source.exists())
        self.assertFalse(sidecar.exists())
        output = self.root / "MatchedMedia" / source.name
        self.assertEqual(piexif.load(str(output))["0th"][piexif.ImageIFD.ImageDescription], b"Restored description")
        self.assertFalse((output.parent / sidecar.name).exists())
        self.assertTrue(Path(summary["report"]).is_file())

    def test_numbered_jsons_restore_distinct_photos(self):
        self.photo()
        self.photo("photo(2).jpg")
        self.sidecar(description="First")
        self.sidecar("photo.jpg(2).json", description="Second")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 2)
        for name, expected in (("photo.jpg", b"First"), ("photo(2).jpg", b"Second")):
            self.assertEqual(piexif.load(str(self.root / "MatchedMedia" / name))["0th"][piexif.ImageIFD.ImageDescription], expected)

    def test_existing_output_is_kept_and_new_result_is_numbered(self):
        source = self.photo()
        self.sidecar(description="New")
        output = self.root / "MatchedMedia" / source.name
        output.parent.mkdir()
        output.write_bytes(b"existing result")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual(output.read_bytes(), b"existing result")
        self.assertTrue((output.parent / "photo(1).jpg").is_file())
        self.assertFalse(source.exists())
        self.assertFalse(list(output.parent.glob(".gpm-*")))

    def test_force_renames_media_with_wrong_extension(self):
        def write(path, *arguments):
            if path.suffix != ".png":
                raise RuntimeError("Not a valid JPG (looks more like a PNG)")

        Image.new("RGB", (8, 8), "red").save(self.root / "photo.jpg", format="PNG")
        self.sidecar()
        with patch("main._write_metadata_once", side_effect=write), patch("main.run_exiftool"), patch("main.set_image_metadata", side_effect=RuntimeError("wrong type")):
            self.assertEqual(self.run_process().get("error"), 1)
            self.assertTrue((self.root / "photo.jpg").is_file())
            summary = self.run_process(force=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue((self.root / "MatchedMedia" / "ForcedMatches" / "photo.png").is_file())
        self.assertFalse((self.root / "photo.jpg.json").exists())

    def test_force_uses_unique_file_with_same_name_and_other_extension(self):
        self.photo()
        self.sidecar("photo.heic.json", title="photo.heic")
        self.assertEqual(self.run_process().get("error"), 1)
        summary = self.run_process(force=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue((self.root / "MatchedMedia" / "ForcedMatches" / "photo.jpg").is_file())

    def test_force_results_are_separated_and_numbered(self):
        source = self.photo()
        self.sidecar()
        output = self.root / "MatchedMedia" / "ForcedMatches" / source.name
        output.parent.mkdir(parents=True)
        output.write_bytes(b"existing result")
        summary = self.run_process(force=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual(output.read_bytes(), b"existing result")
        self.assertTrue((output.parent / "photo(1).jpg").is_file())
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())

    def test_force_recovery_runs_on_a_copy_and_failures_become_unmatched(self):
        source = self.photo()
        original = source.read_bytes()
        self.sidecar()
        with patch("main._write_metadata_once", side_effect=RuntimeError("broken")), patch("main.run_exiftool"), patch("main.set_image_metadata", side_effect=RuntimeError("still broken")):
            summary = self.run_process(force=True)
        self.assertEqual(summary.get("error", 0), 0)
        self.assertEqual(summary.get("unmatched"), 1)
        self.assertEqual(source.read_bytes(), original)
        self.assertTrue((self.root / "photo.jpg.json").is_file())
        self.assertFalse(list(self.root.glob(".gpm-force-*")))
        with Path(summary["report"]).open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["details"].startswith("Force match failed: "))

    def test_force_discards_invalid_gps_instead_of_failing(self):
        self.photo()
        self.sidecar(geoData={"latitude": 200, "longitude": 0})
        self.assertEqual(self.run_process().get("error"), 1)
        self.assertEqual(self.run_process(force=True).get("restored"), 1)

    def test_repeated_run_does_not_process_moved_media_again(self):
        self.photo()
        self.sidecar()
        self.assertEqual(self.run_process().get("restored"), 1)
        self.assertNotIn("restored", self.run_process())
        self.assertEqual(len(list((self.root / "MatchedMedia").glob("*.jpg"))), 1)

    def test_metadata_failure_keeps_sources_and_removes_temporary_files(self):
        source = self.photo()
        sidecar = self.sidecar()
        with patch("main._write_metadata", side_effect=RuntimeError("simulated failure")):
            summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertTrue(source.is_file())
        self.assertTrue(sidecar.is_file())
        self.assertFalse((self.root / "MatchedMedia" / source.name).exists())
        self.assertFalse(list((self.root / "MatchedMedia").glob(".gpm-*")))

    def test_missing_exiftool_does_not_report_video_success(self):
        (self.root / "video.mov").write_bytes(b"video")
        self.sidecar("video.mov.json", "video.mov")
        with patch("exiftool_runner.get_exiftool_path", return_value=None):
            summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertNotIn("restored", summary)
        self.assertTrue((self.root / "video.mov.json").is_file())

    def test_preview_does_not_write_media(self):
        self.photo()
        self.sidecar()
        summary = self.run_process(dry_run=True)
        self.assertEqual(summary.get("preview"), 1)
        self.assertFalse(list((self.root / "MatchedMedia").glob("*.jpg")))

    def test_cancelled_run_keeps_sources(self):
        self.photo()
        self.sidecar()
        cancelled = threading.Event()
        cancelled.set()
        summary = self.run_process(cancel_event=cancelled)
        self.assertTrue(summary.get("cancelled"))
        self.assertTrue((self.root / "photo.jpg").is_file())
        self.assertNotIn("restored", summary)

    def test_conflicting_sidecars_do_not_overwrite_each_other(self):
        self.photo()
        self.sidecar()
        self.sidecar("photo.jpg.supplemental-metadata.json", timestamp=1500000000)
        summary = self.run_process()
        self.assertEqual(summary.get("error"), 2)
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())

    def test_unrelated_same_stem_video_is_not_modified(self):
        self.photo()
        self.sidecar()
        (self.root / "photo.mov").write_bytes(b"unrelated video")
        with patch("main.get_content_identifier", return_value=None), patch("main.set_video_metadata") as writer:
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual(summary.get("unmatched"), 1)
        writer.assert_not_called()
        self.assertFalse((self.root / "MatchedMedia" / "photo.mov").exists())

    def test_confirmed_live_photo_without_video_json_is_restored(self):
        self.photo()
        self.sidecar()
        (self.root / "photo.mov").write_bytes(b"live video")
        with patch("main.get_content_identifier", return_value="same-id"), patch("main.set_image_metadata"), patch("main.set_video_metadata") as writer:
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        writer.assert_called_once()
        self.assertTrue((self.root / "MatchedMedia" / "photo.mov").is_file())
        self.assertFalse((self.root / "photo.mov").exists())
        self.assertFalse((self.root / "photo.jpg.json").exists())

    def test_failed_live_photo_rolls_back_the_whole_output_group(self):
        self.photo()
        self.sidecar()
        (self.root / "photo.mov").write_bytes(b"live video")
        with patch("main.get_content_identifier", return_value="same-id"), patch("main.set_image_metadata"), patch("main.set_video_metadata", side_effect=RuntimeError("video failed")):
            summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertFalse(list((self.root / "MatchedMedia").glob("*.jpg")))
        self.assertFalse(list((self.root / "MatchedMedia").glob("*.mov")))
        self.assertTrue((self.root / "photo.jpg.json").is_file())
        self.assertTrue((self.root / "photo.jpg").is_file())
        self.assertTrue((self.root / "photo.mov").is_file())

    def test_video_with_own_json_keeps_its_metadata(self):
        self.photo()
        self.sidecar()
        (self.root / "photo.mov").write_bytes(b"video")
        self.sidecar("photo.mov.json", "photo.mov", timestamp=1500000000, description="Video description")
        with patch("main.get_content_identifier") as identifier, patch("main.set_video_metadata") as writer:
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 2)
        identifier.assert_not_called()
        self.assertEqual(writer.call_args.args[4:6], (1500000000, "Video description"))

    def test_edited_and_original_media_use_separate_output_folders(self):
        self.photo()
        self.photo("photo-edited.jpg")
        self.sidecar()
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue((self.root / "MatchedMedia" / "photo-edited.jpg").is_file())
        original_output = self.root / "EditedRaw" / "photo.jpg"
        edited_output = self.root / "MatchedMedia" / "photo-edited.jpg"
        self.assertTrue(original_output.is_file())
        for path in (original_output, edited_output):
            self.assertIn(piexif.ExifIFD.DateTimeOriginal, piexif.load(str(path))["Exif"])
        self.assertFalse((self.root / "photo.jpg").exists())
        self.assertFalse((self.root / "photo-edited.jpg").exists())
        self.assertFalse((self.root / "photo.jpg.json").exists())
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())

    def test_shared_png_json_restores_original_and_edited_before_moving(self):
        self.photo("example.png")
        self.photo("example-edited.png")
        self.sidecar("example.png.json", "example.png", description="Shared metadata")
        with patch("main.set_image_metadata") as writer:
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual({Path(arguments.args[0]).name for arguments in writer.call_args_list}, {"example.png", "example-edited.png"})
        for arguments in writer.call_args_list:
            self.assertEqual(arguments.args[4:6], (1000000000, "Shared metadata"))
        self.assertTrue((self.root / "EditedRaw" / "example.png").is_file())
        self.assertTrue((self.root / "MatchedMedia" / "example-edited.png").is_file())
        self.assertFalse((self.root / "example.png.json").exists())

    def test_edited_raw_conflict_numbers_the_whole_group(self):
        original = self.photo()
        self.photo("photo-edited.jpg")
        sidecar = self.sidecar()
        target = self.root / "EditedRaw" / original.name
        target.parent.mkdir()
        target.write_bytes(b"previous original")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual(target.read_bytes(), b"previous original")
        self.assertTrue((self.root / "EditedRaw" / "photo(1).jpg").is_file())
        self.assertTrue((self.root / "MatchedMedia" / "photo-edited(1).jpg").is_file())
        self.assertFalse(sidecar.exists())

    def test_malformed_and_non_media_jsons_are_reported(self):
        (self.root / "broken.json").write_text("{", encoding="utf-8")
        (self.root / "album.json").write_text('{"title": "Album"}', encoding="utf-8")
        summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertEqual(summary.get("skipped"), 1)

    def test_external_drive_without_hard_links_is_supported(self):
        self.photo()
        self.sidecar()
        with patch("main.os.link", side_effect=OSError("hard links not supported")):
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue((self.root / "MatchedMedia" / "photo.jpg").is_file())
        self.assertAlmostEqual((self.root / "MatchedMedia" / "photo.jpg").stat().st_mtime, 1000000000)

    def test_failed_group_move_restores_original_locations(self):
        self.photo()
        self.photo("photo-edited.jpg")
        self.sidecar()
        from main import _move_no_replace
        calls = []

        def fail_second_move(source, destination):
            calls.append(destination)
            if len(calls) == 2:
                raise FileExistsError("concurrent output")
            return _move_no_replace(source, destination)

        with patch("main._move_no_replace", side_effect=fail_second_move):
            summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())
        self.assertFalse((self.root / "MatchedMedia" / "photo-edited.jpg").exists())
        self.assertTrue((self.root / "photo.jpg").is_file())
        self.assertTrue((self.root / "photo-edited.jpg").is_file())
        self.assertTrue((self.root / "photo.jpg.json").is_file())

    def test_edited_photo_with_own_json_uses_its_own_metadata(self):
        self.photo()
        self.photo("photo-edited.jpg")
        self.sidecar(description="Original")
        self.sidecar("photo-edited.jpg.json", "photo-edited.jpg", description="Edited")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 2)
        for folder, name, expected in (("EditedRaw", "photo.jpg", b"Original"), ("MatchedMedia", "photo-edited.jpg", b"Edited")):
            self.assertEqual(piexif.load(str(self.root / folder / name))["0th"][piexif.ImageIFD.ImageDescription], expected)

    def test_invalid_video_sidecar_is_not_replaced_with_photo_metadata(self):
        self.photo()
        self.sidecar()
        (self.root / "photo.mov").write_bytes(b"video")
        (self.root / "photo.mov.json").write_text("{", encoding="utf-8")
        with patch("main.get_content_identifier", return_value="same-id"), patch("main.set_video_metadata") as writer:
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual(summary.get("error"), 1)
        writer.assert_not_called()

    def test_identical_sidecars_are_processed_only_once(self):
        self.photo()
        self.sidecar()
        self.sidecar("photo.jpg.supplemental-metadata.json")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual(summary.get("skipped"), 1)
        self.assertFalse((self.root / "photo.jpg.json").exists())
        self.assertFalse((self.root / "photo.jpg.supplemental-metadata.json").exists())

    def test_json_deletion_failure_returns_media_to_original_location(self):
        self.photo()
        first = self.sidecar()
        second = self.sidecar("photo.jpg.supplemental-metadata.json")
        original_json = first.read_bytes()
        unlink = Path.unlink

        def refuse_second_sidecar(path, *args, **kwargs):
            if path == second:
                raise PermissionError("JSON is locked")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", refuse_second_sidecar):
            summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertTrue((self.root / "photo.jpg").is_file())
        self.assertEqual(first.read_bytes(), original_json)
        self.assertTrue(second.is_file())
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())

    def test_same_names_from_different_folders_share_the_flat_output(self):
        for year in ("Photos from 2019", "Photos from 2020"):
            folder = self.root / year
            folder.mkdir()
            self.photo().rename(folder / "photo.jpg")
            self.sidecar(description=year).rename(folder / "photo.jpg.json")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 2)
        descriptions = {piexif.load(str(self.root / "MatchedMedia" / name))["0th"][piexif.ImageIFD.ImageDescription] for name in ("photo.jpg", "photo(1).jpg")}
        self.assertEqual(descriptions, {b"Photos from 2019", b"Photos from 2020"})

    def test_json_bom_uppercase_suffix_and_exif_gps_fallback(self):
        self.photo()
        path = self.root / "photo.jpg.JSON"
        path.write_text(json.dumps({"title": "photo.jpg", "photoTakenTime": {}, "photoLastModifiedTime": {"timestamp": "1000000000"}, "geoData": {"latitude": 0, "longitude": 0}, "geoDataExif": {"latitude": 41, "longitude": -3}}), encoding="utf-8-sig")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertIn(piexif.GPSIFD.GPSLatitude, piexif.load(str(self.root / "MatchedMedia" / "photo.jpg"))["GPS"])

    def test_invalid_coordinates_are_not_silently_ignored(self):
        self.photo()
        self.sidecar(geoData={"latitude": 95, "longitude": 0})
        summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())

    def test_missing_timestamp_is_not_replaced_with_epoch_zero(self):
        self.photo()
        path = self.sidecar()
        path.write_text('{"title": "photo.jpg", "photoTakenTime": {}}', encoding="utf-8")
        summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())

    def test_ambiguous_matches_are_listed_in_report(self):
        prefix = "x" * 47
        self.photo(prefix + "-one.jpg")
        self.photo(prefix + "-two.jpg")
        self.sidecar(prefix + ".jpg.json", prefix + ".jpg")
        summary = self.run_process()
        with Path(summary["report"]).open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(summary.get("error"), 1)
        self.assertTrue(any("Ambiguous match" in row["details"] for row in rows))
        self.assertEqual(summary.get("unmatched"), 2)

    def test_subfolders_are_flattened_and_outputs_are_not_scanned(self):
        folder = self.root / "Photos from 2020"
        folder.mkdir()
        self.photo().rename(folder / "photo.jpg")
        self.sidecar().rename(folder / "photo.jpg.json")
        existing = folder / "MatchedMedia"
        existing.mkdir()
        (existing / "broken.json").write_text("{", encoding="utf-8")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        self.assertNotIn("error", summary)
        self.assertTrue((self.root / "MatchedMedia" / "photo.jpg").is_file())

    def test_png_uses_exiftool_instead_of_piexif(self):
        self.photo("photo.png")
        self.sidecar("photo.png.json", "photo.png")
        with patch("main.set_image_metadata") as writer:
            summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        writer.assert_called_once()

    def test_mkv_is_reported_as_unsupported_without_false_success(self):
        (self.root / "video.mkv").write_bytes(b"video")
        self.sidecar("video.mkv.json", "video.mkv")
        with patch("main.set_video_metadata") as writer:
            summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        writer.assert_not_called()
        self.assertFalse((self.root / "MatchedMedia" / "video.mkv").exists())

    def test_live_photo_identifier_loss_is_not_reported_as_success(self):
        self.photo()
        self.sidecar()
        (self.root / "photo.mov").write_bytes(b"live video")
        with patch("main.get_content_identifier", side_effect=["same-id", "same-id", None]), patch("main.set_image_metadata"):
            summary = self.run_process()
        self.assertEqual(summary.get("error"), 1)
        self.assertFalse((self.root / "MatchedMedia" / "photo.jpg").exists())
        self.assertTrue((self.root / "photo.jpg.json").is_file())

    def test_in_place_restoration_preserves_subfolders_and_deletes_sidecars(self):
        folder = self.root / "Photos from 2020"
        folder.mkdir()
        photo_path = folder / "photo.jpg"
        Image.new("RGB", (16, 16), "blue").save(photo_path)
        sidecar_path = folder / "photo.jpg.json"
        sidecar_path.write_text(json.dumps({"title": "photo.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")

        summary = self.run_process(in_place=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue(photo_path.is_file())
        self.assertFalse(sidecar_path.exists())
        self.assertFalse((self.root / "MatchedMedia").exists())
        self.assertFalse((self.root / "EditedRaw").exists())
        self.assertTrue(Path(summary["report"]).is_file())
        self.assertEqual(Path(summary["report"]).parent, self.root)

    def test_in_place_multipart_subdirectories_restore_in_place(self):
        folder1 = self.root / "Takeout Part 01" / "Google Photos" / "Photos from 2020"
        folder2 = self.root / "Takeout Part 02" / "Google Photos" / "Photos from 2021"
        folder1.mkdir(parents=True)
        folder2.mkdir(parents=True)

        photo1 = folder1 / "photo1.jpg"
        photo2 = folder2 / "photo2.jpg"
        Image.new("RGB", (16, 16), "green").save(photo1)
        Image.new("RGB", (16, 16), "yellow").save(photo2)

        (folder1 / "photo1.jpg.json").write_text(json.dumps({"title": "photo1.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")
        (folder2 / "photo2.jpg.json").write_text(json.dumps({"title": "photo2.jpg", "photoTakenTime": {"timestamp": "1000000001"}}), encoding="utf-8")

        summary = self.run_process(in_place=True)
        self.assertEqual(summary.get("restored"), 2)
        self.assertTrue(photo1.is_file())
        self.assertTrue(photo2.is_file())
        self.assertFalse((folder1 / "photo1.jpg.json").exists())
        self.assertFalse((folder2 / "photo2.jpg.json").exists())
        self.assertFalse((self.root / "MatchedMedia").exists())

    def test_in_place_edited_and_raw_remain_in_place(self):
        folder = self.root / "Photos from 2020"
        folder.mkdir()
        edited = folder / "photo-edited.jpg"
        raw = folder / "photo.jpg"
        Image.new("RGB", (16, 16), "red").save(edited)
        Image.new("RGB", (16, 16), "red").save(raw)
        (folder / "photo.jpg.json").write_text(json.dumps({"title": "photo.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")

        summary = self.run_process(in_place=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue(edited.is_file())
        self.assertTrue(raw.is_file())
        self.assertFalse((self.root / "MatchedMedia").exists())
        self.assertFalse((self.root / "EditedRaw").exists())
        self.assertFalse((folder / "photo.jpg.json").exists())

    def test_cross_part_archive_split_matches_sibling_folders(self):
        folder1 = self.root / "Takeout Part 01" / "Photos from 2020"
        folder2 = self.root / "Takeout Part 02" / "Photos from 2020"
        folder1.mkdir(parents=True)
        folder2.mkdir(parents=True)
        photo = folder1 / "vacation.jpg"
        Image.new("RGB", (16, 16), "green").save(photo)
        (folder2 / "vacation.jpg.json").write_text(json.dumps({"title": "vacation.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")
        summary = self.run_process(in_place=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue(photo.is_file())
        self.assertFalse((folder2 / "vacation.jpg.json").exists())

    def test_cross_folder_stem_guess_requires_force_match(self):
        album = self.root / "Trip to Paris"
        year = self.root / "Photos from 2021"
        album.mkdir(parents=True)
        year.mkdir(parents=True)
        photo = year / "eiffel.jpg"
        Image.new("RGB", (16, 16), "blue").save(photo)
        (album / "eiffel.jpg.json").write_text(json.dumps({"title": "eiffel.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")
        summary = self.run_process(in_place=True)
        self.assertEqual(summary.get("error"), 1)
        self.assertTrue((album / "eiffel.jpg.json").is_file())
        summary = self.run_process(in_place=True, force=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue(photo.is_file())
        self.assertFalse((album / "eiffel.jpg.json").exists())

    def test_cross_part_match_ignores_media_owned_by_its_own_sidecar(self):
        folder1 = self.root / "Takeout 1" / "Photos from 2020"
        folder2 = self.root / "Takeout 2" / "Photos from 2020"
        folder1.mkdir(parents=True)
        folder2.mkdir(parents=True)
        Image.new("RGB", (16, 16), "green").save(folder1 / "beach.jpg")
        # beach.jpg has its own (broken) sidecar, so a sidecar in another part must not take it.
        (folder1 / "beach.jpg.json").write_text(json.dumps({"title": "beach.jpg", "photoTakenTime": {}}), encoding="utf-8")
        (folder2 / "beach.jpg.json").write_text(json.dumps({"title": "beach.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")
        summary = self.run_process(in_place=True)
        self.assertNotIn("restored", summary)
        self.assertTrue((folder2 / "beach.jpg.json").is_file())

    def test_self_heal_reconstructs_timestamp_from_filename(self):
        self.photo("IMG_20210815_143000.jpg")
        (self.root / "IMG_20210815_143000.jpg.json").write_text(json.dumps({"title": "IMG_20210815_143000.jpg", "photoTakenTime": {}}), encoding="utf-8")
        summary_normal = self.run_process()
        self.assertEqual(summary_normal.get("error"), 1)
        summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)

    def test_self_heal_sanitizes_invalid_gps_coordinates(self):
        self.photo("beach.jpg")
        (self.root / "beach.jpg.json").write_text(json.dumps({
            "title": "beach.jpg",
            "photoTakenTime": {"timestamp": "1500000000"},
            "geoData": {"latitude": 999.0, "longitude": 0.0, "altitude": 0.0}
        }), encoding="utf-8")
        summary_normal = self.run_process()
        self.assertEqual(summary_normal.get("error"), 1)
        summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)

    def test_self_heal_never_invents_a_live_photo_identifier(self):
        self.photo("IMG_0042.jpg")
        video = self.root / "IMG_0042.mov"
        video.write_bytes(b"video bytes")
        self.sidecar("IMG_0042.jpg.json", title="IMG_0042.jpg")
        with patch("main.get_content_identifier", return_value=None), \
             patch("main.set_content_identifier") as set_identifier, \
             patch("main.set_image_metadata"), \
             patch("main.set_video_metadata"):
            summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)
        set_identifier.assert_not_called()
        self.assertTrue(video.is_file())
        self.assertEqual(summary.get("unmatched"), 1)

    def test_self_heal_copies_existing_live_photo_identifier_to_the_video(self):
        self.photo("IMG_0042.jpg")
        video = self.root / "IMG_0042.mov"
        video.write_bytes(b"video bytes")
        self.sidecar("IMG_0042.jpg.json", title="IMG_0042.jpg")
        stored_ids = {"IMG_0042.jpg": "ABC-123"}
        with patch("main.get_content_identifier", side_effect=lambda path, *args: stored_ids.get(Path(path).name)), \
             patch("main.set_content_identifier", side_effect=lambda path, ident, *args: stored_ids.__setitem__(Path(path).name, ident)), \
             patch("main.set_image_metadata"), \
             patch("main.set_video_metadata"):
            summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertEqual(stored_ids["IMG_0042.mov"], "ABC-123")
        self.assertTrue((self.root / "MatchedMedia" / "IMG_0042.mov").is_file())

    def test_preview_never_writes_live_photo_identifiers(self):
        self.photo("IMG_0042.jpg")
        (self.root / "IMG_0042.mov").write_bytes(b"video bytes")
        self.sidecar("IMG_0042.jpg.json", title="IMG_0042.jpg")
        with patch("main.get_content_identifier", side_effect=lambda path, *args: "ABC-123" if path.endswith(".jpg") else None), \
             patch("main.set_content_identifier") as set_identifier:
            summary = self.run_process(self_heal=True, dry_run=True)
        self.assertEqual(summary.get("preview"), 1)
        set_identifier.assert_not_called()
        self.assertFalse((self.root / "MatchedMedia").exists())

    def test_self_heal_never_strips_metadata_and_keeps_json_on_failure(self):
        video = self.photo("clip.png")
        self.sidecar("clip.png.json", "clip.png")
        with patch("main._write_metadata_once", side_effect=RuntimeError("broken")), \
             patch("main.run_exiftool") as exiftool, \
             patch("main.set_image_metadata", side_effect=RuntimeError("still broken")):
            summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("error"), 1)
        self.assertNotIn("restored", summary)
        exiftool.assert_not_called()
        self.assertTrue(video.is_file())
        self.assertTrue((self.root / "clip.png.json").is_file())

    def test_parallel_run_numbers_duplicate_names_instead_of_failing(self):
        for index in range(8):
            folder = self.root / f"Photos from {2010 + index}"
            folder.mkdir()
            Image.new("RGB", (16, 16), "red").save(folder / "IMG_0001.jpg")
            (folder / "IMG_0001.jpg.json").write_text(json.dumps({"title": "IMG_0001.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")
        summary = self.run_process(concurrency=4)
        self.assertEqual(summary.get("restored"), 8)
        self.assertNotIn("error", summary)
        outputs = sorted(path.name for path in (self.root / "MatchedMedia").glob("IMG_0001*.jpg"))
        self.assertEqual(len(outputs), 8)
        self.assertIn("IMG_0001.jpg", outputs)

    def test_parallel_processing_is_opt_in(self):
        from main import _worker_count
        self.assertEqual(_worker_count(None), 1)
        self.assertEqual(_worker_count("not a number"), 1)
        self.assertEqual(_worker_count(3), 3)
        self.assertGreaterEqual(_worker_count("Auto"), 1)
        self.assertLessEqual(_worker_count("Auto"), 4)

    def test_expanded_formats_support_matching(self):
        from matching import detect_media_extension, MEDIA_EXTENSIONS
        for ext in (".dng", ".gif", ".bmp", ".raw", ".cr2", ".nef", ".arw", ".avi", ".wmv"):
            self.assertIn(ext, MEDIA_EXTENSIONS)
        gif_header = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        gif_path = self.root / "animation.gif"
        gif_path.write_bytes(gif_header)
        self.assertEqual(detect_media_extension(gif_path), ".gif")

    def test_creation_time_fallback_when_photo_taken_time_is_epoch_zero(self):
        source = self.photo("vacation.jpg")
        (self.root / "vacation.jpg.json").write_text(json.dumps({
            "title": "vacation.jpg",
            "photoTakenTime": {"timestamp": "0"},
            "creationTime": {"timestamp": "1620000000"}
        }), encoding="utf-8")
        summary = self.run_process()
        self.assertEqual(summary.get("restored"), 1)
        output = self.root / "MatchedMedia" / source.name
        self.assertEqual(int(output.stat().st_mtime), 1620000000)

    def test_parse_filename_timestamp_messaging_patterns(self):
        from metadata import parse_filename_timestamp
        # WhatsApp image & video
        ts_wa = parse_filename_timestamp("IMG-20201015-WA0004.jpg")
        self.assertIsNotNone(ts_wa)
        dt_wa = datetime.fromtimestamp(ts_wa).astimezone()
        self.assertEqual((dt_wa.year, dt_wa.month, dt_wa.day), (2020, 10, 15))

        ts_wa_vid = parse_filename_timestamp("VID-20210325-WA0012.mp4")
        self.assertIsNotNone(ts_wa_vid)
        dt_wa_vid = datetime.fromtimestamp(ts_wa_vid).astimezone()
        self.assertEqual((dt_wa_vid.year, dt_wa_vid.month, dt_wa_vid.day), (2021, 3, 25))

        # Signal pattern
        ts_signal = parse_filename_timestamp("signal-2021-08-15-14-30-22.jpg")
        self.assertIsNotNone(ts_signal)
        dt_sig = datetime.fromtimestamp(ts_signal).astimezone()
        self.assertEqual((dt_sig.year, dt_sig.month, dt_sig.day, dt_sig.hour, dt_sig.minute, dt_sig.second), (2021, 8, 15, 14, 30, 22))

        # Telegram pattern
        ts_tg = parse_filename_timestamp("photo_2022-01-05_09-15-30.jpg")
        self.assertIsNotNone(ts_tg)
        dt_tg = datetime.fromtimestamp(ts_tg).astimezone()
        self.assertEqual((dt_tg.year, dt_tg.month, dt_tg.day, dt_tg.hour, dt_tg.minute, dt_tg.second), (2022, 1, 5, 9, 15, 30))

    def test_container_datetime_fallback_when_sidecar_has_no_time_and_no_filename_regex(self):
        source = self.photo("family.jpg")
        exif_dict = {"0th": {}, "Exif": {piexif.ExifIFD.DateTimeOriginal: b"2021:05:10 11:22:33"}, "GPS": {}, "1st": {}, "thumbnail": None}
        piexif.insert(piexif.dump(exif_dict), str(source))
        (self.root / "family.jpg.json").write_text(json.dumps({
            "title": "family.jpg",
            "photoTakenTime": {}
        }), encoding="utf-8")
        summary_normal = self.run_process()
        self.assertEqual(summary_normal.get("error"), 1)
        summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)
        expected_ts = int(datetime.strptime("2021:05:10 11:22:33", "%Y:%m:%d %H:%M:%S").astimezone().timestamp())
        output = self.root / "MatchedMedia" / source.name
        self.assertEqual(int(output.stat().st_mtime), expected_ts)


class HardwareGovernorTests(unittest.TestCase):
    def test_hardware_specs_detection(self):
        from governor import get_hardware_specs
        specs = get_hardware_specs()
        self.assertGreaterEqual(specs["cores"], 1)
        self.assertGreaterEqual(specs["physical_cores"], 1)
        self.assertGreaterEqual(specs["ram_gb"], 2)
        self.assertGreaterEqual(specs["est_gb"], 5)
        self.assertIn("est_files", specs)
        self.assertEqual(specs["est_min"], 18)

    def test_hardware_note_localization(self):
        from governor import get_hardware_note
        en_note = get_hardware_note("en")
        self.assertIn("Detected:", en_note)
        self.assertIn("threads", en_note)
        self.assertIn("GB RAM", en_note)

        es_note = get_hardware_note("es")
        self.assertIn("Detectado:", es_note)
        self.assertIn("hilos", es_note)
        self.assertIn("GB RAM", es_note)

    def test_adaptive_governor_gentle_mode_on_high_cpu(self):
        from governor import AdaptiveGovernor
        governor = AdaptiveGovernor(check_every=1)
        with patch("psutil.cpu_percent", return_value=85.0), patch("time.sleep") as sleeper:
            governor.govern()
            self.assertEqual(governor.mode, "gentle")
            self.assertGreater(governor.sleep_seconds, 0)
            sleeper.assert_called_once_with(governor.sleep_seconds)

    def test_adaptive_governor_burst_mode_on_low_cpu(self):
        from governor import AdaptiveGovernor
        governor = AdaptiveGovernor(check_every=1)
        with patch("psutil.cpu_percent", return_value=25.0), patch("time.sleep") as sleeper:
            governor.govern()
            self.assertEqual(governor.mode, "burst")
            self.assertEqual(governor.sleep_seconds, 0.0)
            sleeper.assert_not_called()

    def test_adaptive_governor_gc_periodic_collection(self):
        from governor import AdaptiveGovernor
        governor = AdaptiveGovernor(check_every=100, gc_every=5)
        with patch("gc.collect") as gc_mock:
            for _ in range(12):
                governor.govern()
            self.assertEqual(gc_mock.call_count, 2)


class TakeoutConsolidatorTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_is_takeout_partition(self):
        from consolidator import is_takeout_partition
        for name in ("Takeout Part 01", "Takeout", "Takeout 2", "Takeout (1)", "takeout-20240101T000000Z-001", "takeout-002"):
            with self.subTest(name=name):
                folder = self.root / name
                folder.mkdir()
                self.assertTrue(is_takeout_partition(folder))

        for name in ("Random_Folder", "Party 2019", "Apartment", "Departures", "Takeout sushi night", "Takeout_Consolidated"):
            with self.subTest(name=name):
                folder = self.root / name
                folder.mkdir()
                self.assertFalse(is_takeout_partition(folder))

        p2 = self.root / "Random_Folder"
        (p2 / "Google Photos").mkdir()
        self.assertTrue(is_takeout_partition(p2))

    def test_album_names_containing_part_are_not_detected_as_takeout_parts(self):
        from consolidator import detect_multipart_takeout
        google_photos = self.root / "Takeout" / "Google Photos"
        for album in ("Birthday party", "Departure", "Photos from 2020"):
            (google_photos / album).mkdir(parents=True)
        _, partitions = detect_multipart_takeout(google_photos)
        self.assertEqual(partitions, [])

    def test_consolidation_keeps_supplemental_metadata_with_renamed_media(self):
        from consolidator import consolidate_takeout_partitions

        part1 = self.root / "Takeout 1" / "Google Photos" / "Vacation"
        part2 = self.root / "Takeout 2" / "Google Photos" / "Vacation"
        part1.mkdir(parents=True)
        part2.mkdir(parents=True)
        (part1 / "beach.jpg").write_bytes(b"image 1 content")
        (part1 / "beach.jpg.supplemental-metadata.json").write_text('{"title": "beach.jpg", "n": 1}', encoding="utf-8")
        (part2 / "beach.jpg").write_bytes(b"completely different image 2")
        (part2 / "beach.jpg.supplemental-metadata.json").write_text('{"title": "beach.jpg", "n": 2}', encoding="utf-8")

        merged_album = consolidate_takeout_partitions(self.root) / "Vacation"
        self.assertEqual((merged_album / "beach(1).jpg").read_bytes(), b"completely different image 2")
        self.assertIn('"n": 2', (merged_album / "beach(1).jpg.supplemental-metadata.json").read_text(encoding="utf-8"))
        self.assertIn('"n": 1', (merged_album / "beach.jpg.supplemental-metadata.json").read_text(encoding="utf-8"))

    def test_consolidation_dest_name_cannot_escape_the_root(self):
        from consolidator import safe_dest_name
        self.assertEqual(safe_dest_name("..\\..\\Windows"), "_.._Windows")
        self.assertEqual(safe_dest_name("   "), "Takeout_Consolidated")
        self.assertEqual(safe_dest_name(".."), "Takeout_Consolidated")

    def test_preview_never_merges_takeout_parts(self):
        for part in ("Takeout", "Takeout 2"):
            folder = self.root / part / "Google Photos" / "Photos from 2020"
            folder.mkdir(parents=True)
            Image.new("RGB", (16, 16), "red").save(folder / f"{part}.jpg")
            (folder / f"{part}.jpg.json").write_text(json.dumps({"title": f"{part}.jpg", "photoTakenTime": {"timestamp": "1000000000"}}), encoding="utf-8")
        before = sorted(path.relative_to(self.root) for path in self.root.rglob("*"))
        summary = mainProcess(str(self.root), RecordingWindow(), "", dry_run=True, merge_takeouts=True)
        after = sorted(path.relative_to(self.root) for path in self.root.rglob("*"))
        self.assertEqual(summary.get("preview"), 2)
        self.assertEqual(before, after)
        self.assertFalse((self.root / "Takeout_Consolidated").exists())

    def test_consolidate_multi_part_takeouts(self):
        from consolidator import consolidate_takeout_partitions

        part1 = self.root / "Takeout Part 01" / "Google Photos" / "Photos from 2020"
        part2 = self.root / "Takeout Part 02" / "Google Photos" / "Photos from 2020"
        part1.mkdir(parents=True)
        part2.mkdir(parents=True)

        img1 = part1 / "img1.jpg"
        img1.write_bytes(b"content-1")
        (part1 / "img1.jpg.json").write_text('{"title": "img1.jpg"}', encoding="utf-8")

        img2 = part2 / "img2.jpg"
        img2.write_bytes(b"content-2")
        (part2 / "img2.jpg.json").write_text('{"title": "img2.jpg"}', encoding="utf-8")

        target = consolidate_takeout_partitions(self.root)
        self.assertEqual(target, self.root / "Takeout_Consolidated")

        merged_album = target / "Photos from 2020"
        self.assertTrue((merged_album / "img1.jpg").is_file())
        self.assertTrue((merged_album / "img1.jpg.json").is_file())
        self.assertTrue((merged_album / "img2.jpg").is_file())
        self.assertTrue((merged_album / "img2.jpg.json").is_file())

    def test_consolidate_identical_duplicate_skips(self):
        from consolidator import consolidate_takeout_partitions

        part1 = self.root / "Takeout 1" / "Google Photos" / "Vacation"
        part2 = self.root / "Takeout 2" / "Google Photos" / "Vacation"
        part1.mkdir(parents=True)
        part2.mkdir(parents=True)

        (part1 / "beach.jpg").write_bytes(b"identical image content")
        (part2 / "beach.jpg").write_bytes(b"identical image content")

        target = consolidate_takeout_partitions(self.root)
        merged_album = target / "Vacation"
        self.assertTrue((merged_album / "beach.jpg").is_file())
        self.assertFalse((merged_album / "beach(1).jpg").exists())

    def test_consolidate_content_collision_renames_media_and_couples_json(self):
        from consolidator import consolidate_takeout_partitions

        part1 = self.root / "Takeout 1" / "Google Photos" / "Vacation"
        part2 = self.root / "Takeout 2" / "Google Photos" / "Vacation"
        part1.mkdir(parents=True)
        part2.mkdir(parents=True)

        (part1 / "beach.jpg").write_bytes(b"image 1 content")
        (part1 / "beach.jpg.json").write_text('{"title": "beach 1"}', encoding="utf-8")

        (part2 / "beach.jpg").write_bytes(b"completely different image 2")
        (part2 / "beach.jpg.json").write_text('{"title": "beach 2"}', encoding="utf-8")

        target = consolidate_takeout_partitions(self.root)
        merged_album = target / "Vacation"
        self.assertTrue((merged_album / "beach.jpg").is_file())
        self.assertTrue((merged_album / "beach.jpg.json").is_file())
        self.assertTrue((merged_album / "beach(1).jpg").is_file())
        self.assertTrue((merged_album / "beach(1).jpg.json").is_file())


class Version32Tests(unittest.TestCase):
    def test_app_version_is_3_3(self):
        from window import APP_VERSION
        self.assertEqual(APP_VERSION, "3.3")

    def test_merge_takeouts_is_never_persisted(self):
        from preferences import validate_preferences
        prefs = validate_preferences({"merge_takeouts": True, "parallel": True, "self_heal": "yes", "cpu_threads": 64})
        self.assertNotIn("merge_takeouts", prefs)
        self.assertNotIn("cpu_threads", prefs)
        self.assertNotIn("self_heal", prefs)
        self.assertTrue(prefs["parallel"])


class StreamCorruptionAndMotionPhotoRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.window = RecordingWindow()

    def run_process(self, **options):
        return mainProcess(str(self.root), self.window, "", **options)

    def test_damaged_video_is_not_reported_as_restored_and_keeps_its_json(self):
        video = self.root / "truncated.mp4"
        video.write_bytes(b"damaged mp4 data")
        (self.root / "truncated.mp4.json").write_text(json.dumps({
            "title": "truncated.mp4",
            "photoTakenTime": {"timestamp": "1659463715"}
        }), encoding="utf-8")

        for options in ({"self_heal": True}, {"force": True}):
            with self.subTest(options=options), \
                 patch("main.set_video_metadata", side_effect=RuntimeError("ExifTool failed: Error: Truncated mdat atom")), \
                 patch("main.run_exiftool", side_effect=RuntimeError("Error: Truncated mdat atom")):
                summary = self.run_process(**options)
            self.assertNotIn("restored", summary)
            self.assertTrue(video.is_file())
            self.assertTrue((self.root / "truncated.mp4.json").is_file())

    def test_self_heal_motion_photo_without_identifiers_restores_only_the_photo(self):
        photo = self.root / "MVIMG_001.jpg"
        Image.new("RGB", (16, 16), "blue").save(photo)
        video = self.root / "MVIMG_001.mp4"
        video.write_bytes(b"motion video data")
        (self.root / "MVIMG_001.jpg.json").write_text(json.dumps({
            "title": "MVIMG_001.jpg",
            "photoTakenTime": {"timestamp": "1600000000"}
        }), encoding="utf-8")

        with patch("main.get_content_identifier", return_value=None), \
             patch("main.set_content_identifier") as set_identifier, \
             patch("main.set_image_metadata"), \
             patch("main.set_video_metadata"):
            summary = self.run_process(self_heal=True)

        self.assertEqual(summary.get("restored"), 1)
        set_identifier.assert_not_called()
        self.assertTrue((self.root / "MatchedMedia" / "MVIMG_001.jpg").is_file())
        self.assertTrue(video.is_file())

    def test_self_heal_renames_jpeg_disguised_as_png_and_restores_without_error(self):
        # A file named Screenshot.png but whose content is actually a JPEG
        fake_png = self.root / "Screenshot.png"
        Image.new("RGB", (16, 16), "yellow").save(fake_png, format="JPEG")
        (self.root / "Screenshot.png.json").write_text(json.dumps({
            "title": "Screenshot.png",
            "photoTakenTime": {"timestamp": "1720000000"}
        }), encoding="utf-8")

        summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertNotIn("error", summary)
        # Should be renamed to .jpg and placed in output
        self.assertTrue((self.root / "MatchedMedia" / "Screenshot.jpg").is_file())

    def test_self_heal_recovers_empty_or_corrupt_json_sidecar(self):
        photo = self.root / "IMG_20220619_184352.jpg"
        Image.new("RGB", (16, 16), "green").save(photo, format="JPEG")
        # 0-byte JSON sidecar
        (self.root / "IMG_20220619_184352.jpg.json").write_bytes(b"")

        summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertNotIn("error", summary)

    def test_self_heal_keeps_a_truncated_json_that_may_still_hold_metadata(self):
        photo = self.root / "IMG_20200101_120000.jpg"
        Image.new("RGB", (16, 16), "green").save(photo, format="JPEG")
        sidecar = self.root / "IMG_20200101_120000.jpg.json"
        sidecar.write_text('{"title": "IMG_20200101_120000.jpg", "description": "Grandma 90th", "geoData": {"latitude": 41.38, "longitude": 2.17', encoding="utf-8")

        summary = self.run_process(self_heal=True)
        self.assertEqual(summary.get("restored"), 1)
        self.assertTrue(sidecar.is_file())
        self.assertIn("Grandma 90th", sidecar.read_text(encoding="utf-8"))

    def test_parse_filename_timestamp_snapchat_epoch(self):
        from metadata import parse_filename_timestamp
        self.assertEqual(parse_filename_timestamp("Snapchat-1482486059.mp4"), 1482486059)
        self.assertEqual(parse_filename_timestamp("1482486059123.jpg"), 1482486059)
        self.assertIsNone(parse_filename_timestamp("Invoice 1234567890 scan.jpg"))
        self.assertIsNone(parse_filename_timestamp("call +1234567890.mp4"))


class Version33EnterpriseFeaturesTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.window = RecordingWindow()

    def test_crash_proof_journal_immediate_fsync_and_read(self):
        from journal import CrashProofReportJournal
        csv_file = self.root / "matching-journal.csv"
        journal = CrashProofReportJournal(csv_file)
        self.addCleanup(journal.close)
        journal.record("sidecar.json", "photo.jpg", "restored", "exact", "Applied EXIF")
        self.assertEqual(journal.record_count, 1)
        with csv_file.open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["media"], "photo.jpg")
        self.assertEqual(rows[0]["status"], "restored")

    def test_detect_prior_progress_with_partial_journal(self):
        from journal import detect_prior_progress
        # Create media and json
        (self.root / "photo.jpg").write_bytes(b"data")
        (self.root / "orphan.jpg").write_bytes(b"data")
        (self.root / "photo.jpg.json").write_text("{}", encoding="utf-8")
        # Create a mock previous report
        report = self.root / "matching-report-previous.csv"
        report.write_text("json,media,status,rule,details\nphoto.jpg.json,photo.jpg,restored,exact,\n", encoding="utf-8")

        res = detect_prior_progress(self.root)
        self.assertEqual(res["total_media"], 2)
        self.assertEqual(res["total_jsons"], 1)
        self.assertTrue(res["has_prior_report"])
        self.assertEqual(res["prior_restored"], 1)
        self.assertEqual(res["standalone_media"], 1)

    def test_dynamic_folder_metrics_and_eta(self):
        from governor import inspect_folder_metrics, calculate_dynamic_eta
        (self.root / "file1.bin").write_bytes(b"x" * 1024)
        (self.root / "file2.bin").write_bytes(b"y" * 2048)
        metrics = inspect_folder_metrics(self.root)
        self.assertEqual(metrics["total_files"], 2)
        self.assertEqual(metrics["total_bytes"], 3072)
        eta = calculate_dynamic_eta(30000, threads=4)
        self.assertIn("mins", eta)

    def test_concurrency_multi_threaded_execution(self):
        # Create 4 photos and sidecars
        for i in range(4):
            img_path = self.root / f"photo_{i}.jpg"
            Image.new("RGB", (16, 16), "blue").save(img_path, format="JPEG")
            (self.root / f"photo_{i}.jpg.json").write_text(json.dumps({
                "title": f"photo_{i}.jpg",
                "photoTakenTime": {"timestamp": "1720000000"}
            }), encoding="utf-8")

        summary = mainProcess(str(self.root), self.window, "", concurrency=4, self_heal=True)
        self.assertEqual(summary.get("restored"), 4)
        self.assertNotIn("error", summary)
        # Check that matching-journal.csv was written in real-time
        self.assertTrue((self.root / "MatchedMedia" / "matching-journal.csv").is_file())

    def test_detect_multipart_takeout_direct(self):
        from consolidator import detect_multipart_takeout
        p1 = self.root / "Takeout Part 01" / "Google Photos"
        p2 = self.root / "Takeout Part 02" / "Google Photos"
        p1.mkdir(parents=True)
        p2.mkdir(parents=True)
        root_parent, partitions = detect_multipart_takeout(self.root)
        self.assertEqual(root_parent.resolve(), self.root.resolve())
        self.assertEqual(len(partitions), 2)

    def test_detect_multipart_takeout_from_child_part(self):
        from consolidator import detect_multipart_takeout
        p1 = self.root / "Takeout Part 01" / "Google Photos"
        p2 = self.root / "Takeout Part 02" / "Google Photos"
        p1.mkdir(parents=True)
        p2.mkdir(parents=True)
        # Select p1 directly instead of parent
        root_parent, partitions = detect_multipart_takeout(self.root / "Takeout Part 01")
        self.assertEqual(root_parent.resolve(), self.root.resolve())
        self.assertEqual(len(partitions), 2)

    def test_consolidate_custom_dest_folder_name(self):
        from consolidator import consolidate_takeout_partitions
        p1 = self.root / "takeout-001" / "Google Photos"
        p2 = self.root / "takeout-002" / "Google Photos"
        p1.mkdir(parents=True)
        p2.mkdir(parents=True)
        (p1 / "pic1.jpg").write_bytes(b"111")
        (p2 / "pic2.jpg").write_bytes(b"222")
        dest = consolidate_takeout_partitions(self.root, dest_folder_name="Custom_Merged_Archive")
        self.assertEqual(dest.name, "Custom_Merged_Archive")
        self.assertTrue((dest / "pic1.jpg").is_file())
        self.assertTrue((dest / "pic2.jpg").is_file())
        self.assertTrue((dest / ".gpm_consolidated").is_file())

    def test_multipart_dialog_and_translations(self):
        from translations import text
        for lang in ("en", "es"):
            self.assertTrue(text(lang, "multipart_dialog_title"))
            self.assertTrue(text(lang, "multipart_dialog_desc"))
            self.assertIn("4", text(lang, "multipart_detected_parts_header", count=4))
            self.assertTrue(text(lang, "multipart_folder_name_label"))
            self.assertTrue(text(lang, "multipart_confirm"))
            self.assertTrue(text(lang, "multipart_skip"))


if __name__ == "__main__":
    unittest.main()