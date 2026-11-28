"""Redirected state must not silently make the account home a project root."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from dgc import config
from tests.test_pip_cli import CLI_BOOTSTRAP


class ProjectRootIsolationTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory(prefix='dgc-root-isolation-')
        self.addCleanup(temporary.cleanup)
        self.base=Path(temporary.name)
        self.home=self.base/'account';self.home.mkdir()
        self.state=self.home/'lab'/'state'/'isolated-home';self.state.mkdir(parents=True)
        self.root=self.home/'lab'/'non-git';self.root.mkdir()
        (self.home/'.dgc').mkdir(mode=0o700)
        (self.state/'.dgc').mkdir(mode=0o700)
        env=patch.dict(os.environ,{'HOME':str(self.home),'DGC_HOME':str(self.state),'DGC_PROJECT_ROOT':'','DGC_SDK_ISOLATED':''})
        env.start();self.addCleanup(env.stop)
        constants=patch.object(config,'USER_HOME',self.state/'.dgc')
        constants.start();self.addCleanup(constants.stop)

    def test_unmarked_directory_does_not_inherit_original_or_redirected_home(self):
        self.assertEqual(config.find_project_root(self.root),self.root)
        inside=self.state/'work';inside.mkdir()
        self.assertEqual(config.find_project_root(inside),inside)

    def test_the_accounts_own_dgc_is_no_marker_when_home_points_elsewhere(self):
        # Seen live (12 Nov): HOME set to a folder inside the account's home (a test home); a non-Git folder under it
        # walked up to the account's own ~/.dgc, took it for a project's, and its session's project became the whole
        # account home. The account's home is the system's record of it, not $HOME.
        with patch.dict(os.environ,{'HOME':str(self.state),'DGC_HOME':''}), \
             patch.object(config,'_account_home',return_value=self.home,create=True):
            self.assertEqual(config.find_project_root(self.root),self.root)
            inside=self.state/'orchard';inside.mkdir()
            self.assertEqual(config.find_project_root(inside),inside)
            (self.home/'.git').mkdir()
            self.assertEqual(config.find_project_root(self.root),self.home,'a home that is a Git project still is one')

    def test_genuine_project_markers_and_explicit_pins_keep_their_precedence(self):
        project=self.root/'project';project.mkdir()
        child=project/'child';child.mkdir()
        for marker in ('.git','DGC.md','.dgc'):
            path=project/marker
            if marker=='DGC.md':path.write_text('Project instructions')
            else:path.mkdir()
            with self.subTest(marker=marker):self.assertEqual(config.find_project_root(child),project)
            if path.is_dir():path.rmdir()
            else:path.unlink()
        with patch.dict(os.environ,{'DGC_PROJECT_ROOT':str(project)}):
            self.assertEqual(config.find_project_root(child),project)
        (project/'.git').mkdir()
        with patch.dict(os.environ,{'DGC_SDK_ISOLATED':'1'}):
            self.assertEqual(config.find_project_root(child),child)

    def test_under_wsl_the_windows_accounts_own_dgc_is_no_marker(self):
        # C:\Users\dgc\.dgc (the extension's locks, peers and logs before DGC is set up in its distro) seen from
        # the distro as /mnt/c/Users/dgc/.dgc: a session in C:\Users\dgc\proj worked in the whole Windows home (28 Nov).
        mnt=self.root/'mnt';windows_home=mnt/'c'/'Users'/'dgc';(windows_home/'.dgc'/'peers').mkdir(parents=True)
        project=windows_home/'proj';(project/'src').mkdir(parents=True)
        from dgc import wsl
        with patch.object(wsl,'version',return_value=2),patch.object(wsl,'drive_root',return_value=mnt):
            self.assertEqual(config.find_project_root(project/'src'),project/'src')
            self.assertEqual(config.find_project_root(project),project)
            (project/'.dgc').mkdir()                      # a project's own .dgc still counts
            self.assertEqual(config.find_project_root(project/'src'),project)
            (project/'.dgc').rmdir()
            (windows_home/'.git').mkdir()                 # and a Windows home in Git is that project, as anywhere
            self.assertEqual(config.find_project_root(project/'src'),windows_home)
            (windows_home/'.git').rmdir()
        with patch.object(wsl,'version',return_value=0):  # not WSL: a folder named Users is any folder
            self.assertEqual(config.find_project_root(project/'src'),windows_home)

    def test_home_can_still_be_an_explicit_git_project(self):
        (self.home/'.git').mkdir()
        self.assertEqual(config.find_project_root(self.root),self.home)

    def test_alias_of_global_state_does_not_become_project_marker(self):
        project=self.root/'project';project.mkdir()
        (project/'.dgc').symlink_to(self.home/'.dgc',target_is_directory=True)
        child=project/'child';child.mkdir()
        self.assertEqual(config.find_project_root(child),child)

    def test_real_cli_under_account_home_registers_only_actual_non_git_directory(self):
        sentinel=self.home/'.dgc'/'config.json';sentinel.write_text('{"local_fixture":"untouched"}')
        before=sentinel.read_bytes()
        env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[1]),'PYTHONDONTWRITEBYTECODE':'1','DGC_SKIP_EXTENSION':'1'}
        def invoke(*args):
            result=subprocess.run([sys.executable,'-c',CLI_BOOTSTRAP,'pips',*args,'--json'],
                cwd=self.root,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            return json.loads(result.stdout)
        invoke('enable')
        job=invoke('create','Folder reviewer','--goal','Inspect this folder')['pip']
        shown=invoke('workspace','show')
        self.assertEqual(shown['binding']['canonical_root'],str(self.root))
        self.assertEqual(shown['workspace']['id'],job['workspace_id'])
        self.assertNotEqual(shown['binding']['canonical_root'],str(self.home))
        self.assertEqual(sentinel.read_bytes(),before)
        self.assertFalse((self.root/'.dgc').exists())


if __name__=='__main__':unittest.main()
