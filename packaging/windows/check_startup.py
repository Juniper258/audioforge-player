"""Run with the installed Windows runtime and pass the installed app directory."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

root = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(root / 'player'))
tmp = tempfile.TemporaryDirectory()
work = Path(tmp.name)
for var in ('AF_DATA','AF_CACHE','APPDATA','LOCALAPPDATA'):
    os.environ[var] = str(work / var)
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    os.environ['AF_PLAYER_PORT'] = str(s.getsockname()[1])
import desktop_windows as win
import update_engine as updates
import windows_startup as startup
win.prepare_path(root)

class WindowsTests(unittest.TestCase):
    def test_selfcheck_skips_pending(self):
        with patch.object(win.update_launcher,'handoff',side_effect=AssertionError):
            self.assertEqual(win.launch(root,['--selfcheck']),0)

    def test_pending_locked(self):
        cache = work / 'cache'
        (cache / updates.PENDING).mkdir(parents=True)
        with patch.object(updates,'eligible',return_value=False), patch.object(updates.shutil,'rmtree',side_effect=PermissionError):
            self.assertTrue(updates.apply_pending(cache,work/'app',lambda:True))

    def test_readonly_update_cache(self):
        cache = work / 'readonly'
        (cache / updates.PENDING).mkdir(parents=True)
        with patch.object(win.store,'cache_dir',return_value=cache), patch.object(updates,'file_lock',side_effect=PermissionError), patch('socket.create_connection',side_effect=OSError):
            self.assertIsNone(win.update_launcher.handoff(root,[],47661))
            (cache / updates.JOURNAL).touch()
            with self.assertRaises(PermissionError):
                win.update_launcher.handoff(root,[],47661)

    def test_forced_browser(self):
        with patch.object(win,'start_server',return_value=None), patch.object(win,'run_browser',return_value=0) as browser:
            self.assertEqual(win.main(root,['--browser'],''),0)
            browser.assert_called_once()

    def test_no_dialog_in_selfcheck(self):
        with patch.object(sys,'argv',['player-app','--selfcheck']):
            startup.report_failure('Expected test error',box=lambda *_: self.fail('modal dialog'))

    def test_no_webview(self):
        with patch.object(win,'webview2_installed',return_value=False), patch.object(win,'start_server',return_value=None), patch.object(win,'run_browser',return_value=0) as browser:
            self.assertEqual(win.run_window(root,''),0)
            browser.assert_called_once()

    def test_startup_exception(self):
        import pystray
        with patch.object(win,'webview2_installed',return_value=True), patch.object(win,'start_server',return_value=None), patch.object(pystray,'Icon',side_effect=OSError('tray')), patch.object(win,'run_browser',return_value=0):
            self.assertEqual(win.run_window(root,''),0)

    def test_invalid_port(self):
        for value in ('-1','0','70000','bad'):
            with patch.dict(os.environ,AF_PLAYER_PORT=value):
                self.assertEqual(win.configured_port(),win.DEFAULT_PORT)

    def test_browser_unavailable(self):
        with patch.object(win.webbrowser,'open',return_value=False),self.assertRaises(SystemExit):
            win.run_browser(None,'')

    def test_old_server(self):
        from io import BytesIO
        with patch.object(win,'up',return_value=True), patch.object(win.urllib.request,'urlopen',return_value=BytesIO(b'{"version":"1.1.4"}')):
            with self.assertRaisesRegex(SystemExit, 'Quit the other'):
                win.start_server(root,'')

    def test_start_stop(self):
        proc=win.start_server(root,'')
        self.assertIsNotNone(proc)
        try:
            self.assertIsNone(win.start_server(root,''))
            for path in ('','api/state'):
                with urlopen(win.URL+path,timeout=5) as result:
                    self.assertEqual(result.status,200)
                    self.assertTrue(result.read())
        finally:
            win.stop_server(proc)
        self.assertIsNotNone(proc.poll())

if __name__=='__main__':
    unittest.main(verbosity=2)
