from pathlib import Path
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest


class TestBuildSandboxScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo_root = Path(__file__).resolve().parents[1]
        cls.bootstrap = (cls.repo_root / "bootstrap.sh").read_text()
        cls.script = (
            cls.repo_root / "scripts" / "bootstrap" / "build_sandbox.sh"
        ).read_text()
        cls.model_script = (
            cls.repo_root / "scripts" / "bootstrap" / "build_models.sh"
        ).read_text()
        cls.subset_script = (
            cls.repo_root / "scripts" / "bootstrap" / "build_venv_subset.sh"
        ).read_text()
        cls.subset_environment = (
            cls.repo_root / "scripts" / "bootstrap" / "conda" / "venv_subset.yaml"
        ).read_text()
        cls.subset_linux_lock = (
            cls.repo_root
            / "scripts"
            / "bootstrap"
            / "conda"
            / "venv_subset.linux-64.lock"
        ).read_text()
        cls.profile = (cls.repo_root / "sandbox_activate.sh").read_text()

    def test_bootstrap_uses_internal_script_directory(self):
        self.assertIn("./scripts/bootstrap/build_sandbox.sh", self.bootstrap)
        self.assertIn("./scripts/bootstrap/build_venv_subset.sh", self.bootstrap)
        self.assertIn("./scripts/bootstrap/build_models.sh", self.bootstrap)
        self.assertNotIn("--env", self.bootstrap)
        self.assertNotIn("cp configs/sandbox_profile.sh", self.bootstrap)
        self.assertNotIn("source ./sandbox_profile.sh", self.bootstrap)
        self.assertIn("  source ./sandbox_activate.sh", self.bootstrap)
        self.assertNotIn("./utils/build_sandbox.sh", self.bootstrap)
        self.assertNotIn("./utils/sandbox_env.sh", self.bootstrap)

    def test_removed_environment_option_is_rejected(self):
        result = subprocess.run(
            [str(self.repo_root / "bootstrap.sh"), "--env"],
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("Unknown option: --env", result.stdout)

    def test_environment_definitions_use_internal_script_directory(self):
        self.assertIn('local conda_dir="$SANDBOX_DIR/scripts/bootstrap/conda"', self.script)
        self.assertIn('"$conda_dir/venv_sandbox.yaml"', self.script)
        self.assertIn('"$conda_dir/venv_forcing.yaml"', self.script)
        conda_dir = self.repo_root / "scripts" / "bootstrap" / "conda"
        for name in ("venv_sandbox.yaml", "venv_forcing.yaml", "requirements_forcing.txt", "venv_subset.yaml"):
            self.assertTrue((conda_dir / name).is_file(), name)
        self.assertIn("-r requirements_forcing.txt", (conda_dir / "venv_forcing.yaml").read_text())

    def test_does_not_require_uv(self):
        self.assertNotIn("uv pip install", self.script)
        self.assertNotIn("pip install uv", self.script)

    def test_build_parallelism_uses_profile_setting(self):
        self.assertIn(
            'export SANDBOX_BUILD_JOBS="${SANDBOX_BUILD_JOBS:-2}"',
            self.profile,
        )
        self.assertIn('BUILD_JOBS=${SANDBOX_BUILD_JOBS:-2}', self.model_script)
        self.assertEqual(
            self.model_script.count('--parallel "$BUILD_JOBS"'),
            2,
        )

    def test_profile_exposes_sandbox_shared_libraries_on_linux(self):
        # The behavior is tested in
        # test_activation_replaces_another_checkouts_environment_in_the_paths.
        self.assertIn('sandbox_reset_list LD_LIBRARY_PATH "$SANDBOX_LIB"', self.profile)
        self.assertIn('sandbox_reset_list LIBRARY_PATH "$SANDBOX_LIB"', self.profile)
        self.assertIn('sandbox_reset_list LD_PRELOAD "$SANDBOX_PRELOAD"', self.profile)
        self.assertIn("for SANDBOX_NAME in libstdc++.so.6 libexpat.so.1; do", self.profile)

    def test_subset_uses_binary_rann_dependency(self):
        self.assertIn("  - r-rann", self.subset_environment)
        self.assertIn("requireNamespace(\"RANN\"", self.subset_script)
        self.assertIn("-c conda-forge r-rann", self.subset_script)
        self.assertIn("# platform: linux-64", self.subset_linux_lock)
        self.assertIn("/r-rann-", self.subset_linux_lock)

    def test_subset_validates_platform_specific_lockfile(self):
        self.assertIn(
            'if ! lockfile_matches_platform "$LOCKFILE"',
            self.subset_script,
        )
        self.assertIn("GENERATE_LOCKFILE=true", self.subset_script)

    def test_installs_with_target_environment_python(self):
        self.assertIn(
            '"$SANDBOX_PYTHON" -m pip install -e \'.[test]\'',
            self.script,
        )

    def test_only_pixi_and_conda_build_environments(self):
        # The Python venv build was removed; conda creates its own Python.
        self.assertNotIn("-m venv", self.script)
        self.assertNotIn("PYTHON_CMD", self.script)
        self.assertNotIn("Python >= 3.11", self.bootstrap)
        self.assertNotIn("fallback", self.bootstrap)

    def _conda_build_helpers(self, root):
        """Run create_or_update_conda_environment with a solver that records its call."""
        solver = root / "solver"
        solver.write_text(
            '#!/bin/sh\necho "$@" >> "$SOLVER_LOG"\n'
            'while [ $# -gt 0 ]; do [ "$1" = -p ] && mkdir -p "$2/conda-meta"; shift; done\n'
        )
        solver.chmod(0o755)
        env = {
            **os.environ,
            "SANDBOX_DIR": str(self.repo_root),
            "SANDBOX_BUILD_DIR": str(root / "build"),
            "SANDBOX_DATA_DIR": str(root / "data"),
            "NGEN_DIR": str(root / "build" / "ngen"),
            "SANDBOX_ENV": str(root / "build" / "venv" / "sandbox"),
            "FORCING_ENV": str(root / "build" / "venv" / "forcing"),
            "BUILD_SANDBOX": "OFF",
            "SOLVER_LOG": str(root / "solver.log"),
        }
        script = self.repo_root / "scripts" / "bootstrap" / "build_sandbox.sh"

        def run(env_path):
            return subprocess.run(
                [
                    "bash", "-c",
                    'source "$1" >/dev/null && create_or_update_conda_environment "$2" "$3" env.yaml',
                    "_", str(script), str(solver), str(env_path),
                ],
                env=env, capture_output=True, text=True,
            )

        return run, root / "solver.log"

    def test_conda_build_replaces_a_pixi_link_and_keeps_the_pixi_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run, log = self._conda_build_helpers(root)
            pixi_prefix = root / "build" / "pixi_envs" / "sandbox"
            (pixi_prefix / "conda-meta").mkdir(parents=True)
            env_path = root / "build" / "venv" / "sandbox"
            env_path.parent.mkdir(parents=True)
            env_path.symlink_to(pixi_prefix)

            result = run(env_path)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(env_path.is_symlink())
            self.assertTrue((pixi_prefix / "conda-meta").is_dir())
            self.assertIn(f"env create -y -p {env_path}", log.read_text())

    def test_conda_build_moves_an_old_venv_aside(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run, log = self._conda_build_helpers(root)
            env_path = root / "build" / "venv" / "sandbox"
            env_path.mkdir(parents=True)
            (env_path / "pyvenv.cfg").write_text("home = /usr/bin\n")

            result = run(env_path)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Moved the previous environment to:", result.stdout)
            self.assertEqual(len(list(env_path.parent.glob("sandbox.pre-conda.*"))), 1)
            self.assertIn("env create -y -p", log.read_text())

    def test_conda_build_updates_an_existing_conda_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run, log = self._conda_build_helpers(root)
            env_path = root / "build" / "venv" / "sandbox"
            (env_path / "conda-meta").mkdir(parents=True)

            result = run(env_path)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"env update -p {env_path}", log.read_text())

    def test_finds_module_conda_through_conda_exe(self):
        self.assertIn('if [ -n "${CONDA_EXE:-}" ]', self.script)
        self.assertIn(
            'eval "$("$CONDA_EXE_PATH" shell.bash hook)"',
            self.script,
        )
        self.assertIn(
            'status_ok "conda: $CONDA_EXE (from CONDA_EXE)"',
            self.bootstrap,
        )

    def test_ignores_unrelated_build_environment_variable(self):
        self.assertNotIn("BUILD_SANDBOX=${BUILD:-ON}", self.script)
        self.assertIn(
            "BUILD_SANDBOX=${BUILD_SANDBOX:-ON}",
            self.script,
        )

    def test_internal_environment_load_does_not_edit_shell_startup(self):
        environment_script = (
            self.repo_root / "scripts" / "bootstrap" / "sandbox_env.sh"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(root / "home"),
                    "SHELL": "/bin/bash",
                    "SANDBOX_BUILD_DIR": str(root / "build"),
                    "SANDBOX_DATA_DIR": str(root / "data"),
                    "SANDBOX_CONDARC": str(root / "build" / "condarc"),
                }
            )
            (root / "home").mkdir()

            subprocess.run(
                [
                    "bash",
                    "-c",
                    f'set -u; source "{environment_script}"',
                ],
                check=True,
                env=env,
            )

            self.assertFalse((root / "home" / ".bashrc").exists())

    def _profile_checkout(self, root):
        """A minimal checkout with sandbox_activate.sh, its helper, and the settings example."""
        (root / "scripts" / "bootstrap").mkdir(parents=True)
        (root / "configs").mkdir()
        shutil.copy2(self.repo_root / "sandbox_activate.sh", root / "sandbox_activate.sh")
        shutil.copy2(
            self.repo_root / "scripts" / "bootstrap" / "sandbox_env.sh",
            root / "scripts" / "bootstrap" / "sandbox_env.sh",
        )
        shutil.copy2(
            self.repo_root / "configs" / "sandbox_settings.example.sh",
            root / "configs" / "sandbox_settings.example.sh",
        )
        return root.resolve()

    def _clean_profile_env(self, extra_path=None):
        env = os.environ.copy()
        for name in (
            "SANDBOX_REPO",
            "SANDBOX_DIR",
            "SANDBOX_BUILD_DIR",
            "SANDBOX_DATA_DIR",
            "SANDBOX_CONDARC",
            "SANDBOX_PROFILE",
            "SANDBOX_SETTINGS",
            "CC",
            "CXX",
            "FC",
            "F90",
            "F77",
        ):
            env.pop(name, None)
        if extra_path:
            env["PATH"] = f"{extra_path}{os.pathsep}{env['PATH']}"
        return env

    def test_profile_loads_from_repository_root_in_bash_and_zsh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._profile_checkout(Path(tmp) / "NextGenSandbox")
            wrapper_dir = root / "wrappers"
            wrapper_dir.mkdir()
            for name in ("mpicc", "mpicxx", "mpifort"):
                wrapper = wrapper_dir / name
                wrapper.write_text("#!/usr/bin/env sh\nexit 0\n")
                wrapper.chmod(0o755)

            for shell in ("bash", "zsh"):
                executable = shutil.which(shell)
                if executable is None:
                    continue
                with self.subTest(shell=shell):
                    (root / "sandbox_settings.sh").unlink(missing_ok=True)
                    env = self._clean_profile_env(wrapper_dir)
                    env["CC"] = "/unrelated/cc"
                    env["CXX"] = "/unrelated/cxx"
                    env["FC"] = "/unrelated/fc"

                    subprocess.run(
                        [
                            executable,
                            "-c",
                            (
                                'source "$1" >/dev/null; '
                                'test "$SANDBOX_DIR" = "$2"; '
                                'test "$SANDBOX_PROFILE" = "$1"; '
                                'test ! -e "$SANDBOX_BUILD_DIR"; '
                                'test ! -e "$SANDBOX_DATA_DIR"; '
                                'test "$CC" = "$3/mpicc"; '
                                'test "$CXX" = "$3/mpicxx"; '
                                'test "$FC" = "$3/mpifort"; '
                                'test "$F90" = "$FC"; '
                                'test "$SANDBOX_SETTINGS" = "$2/sandbox_settings.sh"; '
                                'test -f "$2/sandbox_settings.sh"'
                            ),
                            "_",
                            str(root / "sandbox_activate.sh"),
                            str(root),
                            str(wrapper_dir),
                        ],
                        check=True,
                        env=env,
                    )


    def test_profile_keeps_compilers_and_paths_from_settings_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._profile_checkout(Path(tmp) / "NextGenSandbox")
            wrapper_dir = root / "wrappers"
            wrapper_dir.mkdir()
            for name in ("mpicc", "mpicxx", "mpifort"):
                wrapper = wrapper_dir / name
                wrapper.write_text("#!/usr/bin/env sh\nexit 0\n")
                wrapper.chmod(0o755)
            (root / "sandbox_settings.sh").write_text(
                'export CC=/site/cc\nexport SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/gcc"\n'
            )
            env = self._clean_profile_env(wrapper_dir)
            env["CC"] = "/unrelated/cc"

            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    'source "$1" >/dev/null; echo "$CC|$CXX|$SANDBOX_BUILD_DIR"',
                    "_",
                    str(root / "sandbox_activate.sh"),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(
                result.stdout.strip(),
                f"/site/cc|{wrapper_dir}/mpicxx|{root}/build/gcc",
            )

    def test_profile_selects_and_validates_settings_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._profile_checkout(Path(tmp) / "NextGenSandbox")
            (root / "sandbox_settings.sh").write_text("# personal settings\n")
            (root / "sandbox_settings_intel.sh").write_text(
                'export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/intel"\n'
            )

            env = self._clean_profile_env()
            env["SANDBOX_SETTINGS"] = "sandbox_settings_intel.sh"
            result = subprocess.run(
                ["bash", "-c", 'source "$1"; echo "BUILD=$SANDBOX_BUILD_DIR"', "_",
                 str(root / "sandbox_activate.sh")],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn(f"Settings   : {root}/sandbox_settings_intel.sh", result.stdout)
            self.assertIn(f"BUILD={root}/build/intel", result.stdout)
            self.assertEqual(
                (root / "sandbox_settings.sh").read_text(), "# personal settings\n"
            )

            env["SANDBOX_SETTINGS"] = "missing_settings.sh"
            result = subprocess.run(
                ["bash", "-c", 'source "$1"; echo "status=$?"', "_",
                 str(root / "sandbox_activate.sh")],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertIn("ERROR: Settings file not found", result.stdout)
            self.assertIn("status=1", result.stdout)

    def test_activation_works_with_the_shell_options_of_launcher_jobs(self):
        # The coordinator and worker jobs source sandbox_activate.sh after
        # "set -euo pipefail": a command that fails there ends the job without
        # a message. A pixi environment may have no etc/conda/activate.d.
        for system in ("Linux", "Darwin"):
            for scripts in ("no folder", "empty folder", "one script"):
                with self.subTest(system=system, activate_d=scripts), \
                        tempfile.TemporaryDirectory() as tmp:
                    root = self._profile_checkout(Path(tmp) / "NextGenSandbox")
                    sandbox_env = root / "build" / "venv" / "sandbox"
                    (sandbox_env / "bin").mkdir(parents=True)
                    (sandbox_env / "lib").mkdir()
                    (sandbox_env / "conda-meta").mkdir()
                    (sandbox_env / "conda-meta" / "pixi").write_text("{}")
                    python = sandbox_env / "bin" / "python"
                    python.write_text("#!/usr/bin/env sh\nexit 0\n")
                    python.chmod(0o755)
                    activate_d = sandbox_env / "etc" / "conda" / "activate.d"
                    if scripts != "no folder":
                        activate_d.mkdir(parents=True)
                    if scripts == "one script":
                        (activate_d / "a.sh").write_text("export FROM_ENV=yes\n")

                    env = self._clean_profile_env()
                    for name in ("LD_LIBRARY_PATH", "LIBRARY_PATH", "LD_PRELOAD", "FROM_ENV"):
                        env.pop(name, None)
                    result = subprocess.run(
                        [
                            "bash",
                            "-c",
                            f"uname() {{ echo {system}; }}; set -euo pipefail; "
                            'source "$1"; echo "loaded FROM_ENV=${FROM_ENV:-no}"',
                            "_",
                            str(root / "sandbox_activate.sh"),
                        ],
                        env=env,
                        capture_output=True,
                        text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    expected = "yes" if scripts == "one script" else "no"
                    self.assertIn(f"loaded FROM_ENV={expected}", result.stdout)

    def test_activation_replaces_another_checkouts_environment_in_the_paths(self):
        # Two checkouts in one shell: the one sourced last must come first, or
        # ngen loads one environment's Python with the other's libraries. A
        # pixi environment has no libstdc++.so.6 of its own to preload, but the
        # other checkout's must still go. The environment's expat is preloaded
        # in both cases.
        if not sys.platform.startswith("linux"):
            self.skipTest("library paths are set on Linux only")
        for has_stdcxx in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                root = self._profile_checkout(Path(tmp) / "ng_sandbox_x")
                (root / "sandbox_settings.sh").write_text('export SANDBOX_BUILD_DIR="$SANDBOX_REPO/build/gcc"\n')
                env_dir = root / "build" / "gcc" / "venv" / "sandbox"
                (env_dir / "bin").mkdir(parents=True)
                (env_dir / "lib").mkdir()
                (env_dir / "conda-meta").mkdir()
                (env_dir / "conda-meta" / "pixi").write_text("")
                if has_stdcxx:
                    (env_dir / "lib" / "libstdc++.so.6").write_text("")
                (env_dir / "lib" / "libexpat.so.1").write_text("")
                python = env_dir / "bin" / "python"
                python.write_text("#!/bin/sh\nexit 0\n")
                python.chmod(0o755)

                other = Path(tmp) / "NextGenSandbox" / "build" / "gcc" / "venv" / "sandbox"
                env = self._clean_profile_env()
                env["LD_LIBRARY_PATH"] = f"{other}/lib:/opt/netcdf/lib:{env_dir}/lib"
                env["LD_PRELOAD"] = f"{other}/lib/libstdc++.so.6:{other}/lib/libexpat.so.1"
                env["LIBRARY_PATH"] = f"{other}/lib"
                env["PATH"] = f"{other}/bin:{env['PATH']}"

                for shell in ("bash", "zsh"):
                    executable = shutil.which(shell)
                    if executable is None:
                        continue
                    with self.subTest(shell=shell, has_stdcxx=has_stdcxx):
                        result = subprocess.run(
                            [
                                executable,
                                "-c",
                                'source "$1" >/dev/null; source "$1" >/dev/null; '
                                'printf "%s\\n" "$LD_LIBRARY_PATH" "${LD_PRELOAD-unset}" '
                                '"${LIBRARY_PATH-unset}" "$PATH"',
                                "_",
                                str(root / "sandbox_activate.sh"),
                            ],
                            env=env,
                            capture_output=True,
                            text=True,
                            check=True,
                        )
                        ld_library_path, ld_preload, library_path, path = result.stdout.splitlines()
                        self.assertEqual(ld_library_path, f"{env_dir}/lib:/opt/netcdf/lib")
                        expat = f"{env_dir}/lib/libexpat.so.1"
                        if has_stdcxx:
                            self.assertEqual(ld_preload, f"{env_dir}/lib/libstdc++.so.6:{expat}")
                            self.assertEqual(library_path, f"{env_dir}/lib")
                        else:
                            self.assertEqual(ld_preload, expat)
                            self.assertEqual(library_path, "unset")
                        self.assertTrue(path.startswith(f"{env_dir}/bin:"))
                        self.assertNotIn(str(other), path)

    def test_settings_files_are_ignored_and_profile_is_tracked(self):
        gitignore = (self.repo_root / ".gitignore").read_text().splitlines()
        self.assertIn("/sandbox_settings*.sh", gitignore)
        # Old copies made from configs/sandbox_profile.sh stay ignored and untouched.
        self.assertIn("/sandbox_profile.sh", gitignore)
        self.assertNotIn("/sandbox_activate.sh", gitignore)
        self.assertTrue((self.repo_root / "sandbox_activate.sh").is_file())
        self.assertFalse((self.repo_root / "configs" / "sandbox_activate.sh").exists())
        self.assertTrue((self.repo_root / "configs" / "sandbox_settings.example.sh").is_file())

    def test_check_lists_lines_changed_in_old_profile_copy(self):
        template = (
            "#!/usr/bin/env bash\n"
            "# Uncomment and adjust on HPC systems:\n"
            "# module load gcc openmpi\n"
            'export SANDBOX_BUILD_DIR="${SANDBOX_BUILD_DIR:-$SANDBOX_REPO/build}"\n'
            "if command -v mpicc >/dev/null 2>&1; then\n"
            '    export CC="$(command -v mpicc)"\n'
            "fi\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / "configs").mkdir(parents=True)
            (root / "scripts" / "bootstrap").mkdir(parents=True)
            for name in ("bootstrap.sh", "scripts/bootstrap/pixi_envs.sh"):
                shutil.copy2(self.repo_root / name, root / name)
            (root / "configs" / "sandbox_profile.sh").write_text(template)
            git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-qm", "template"], check=True)
            subprocess.run([*git, "rm", "-q", "configs/sandbox_profile.sh"], check=True)
            subprocess.run([*git, "commit", "-qm", "remove template"], check=True)

            unchanged = Path(tmp) / "unchanged.sh"
            unchanged.write_text(template)
            edited = Path(tmp) / "edited.sh"
            edited.write_text(
                template.replace("# module load gcc openmpi", "module load gcc/13 openmpi/4")
                .replace("$SANDBOX_REPO/build}", "/scratch/me/build}")
                + "\n# my compilers\nexport FC=gfortran\n"
            )

            def check(repo, profile):
                return subprocess.run(
                    [str(repo / "bootstrap.sh"), "--check"],
                    cwd=repo,
                    env={"PATH": os.environ["PATH"], "HOME": tmp, "TERM": "dumb",
                         "SANDBOX_PROFILE": str(profile)},
                    capture_output=True,
                    text=True,
                ).stdout

            output = check(root, unchanged)
            self.assertIn("This copy is the unchanged template from commit", output)
            self.assertIn("Delete your unchanged old profile copy", output)

            output = check(root, edited)
            self.assertIn("Lines you added or changed", output)
            listed = output.split("Move these into sandbox_settings.sh:")[1].split("Full comparison:")[0]
            self.assertEqual(
                [line.strip() for line in listed.strip().splitlines()],
                [
                    "module load gcc/13 openmpi/4",
                    'export SANDBOX_BUILD_DIR="${SANDBOX_BUILD_DIR:-/scratch/me/build}"',
                    "export FC=gfortran",
                ],
            )
            self.assertNotIn("command -v mpicc", listed)

            no_history = Path(tmp) / "no_history"
            (no_history / "scripts" / "bootstrap").mkdir(parents=True)
            for name in ("bootstrap.sh", "scripts/bootstrap/pixi_envs.sh"):
                shutil.copy2(self.repo_root / name, no_history / name)
            output = check(no_history, edited)
            self.assertIn("changes cannot be listed", output)

    def test_check_flags_profiles_copied_from_old_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_copy = Path(tmp) / "sandbox_profile_intel.sh"
            old_copy.write_text("# old full copy\n")
            base_env = {"PATH": os.environ["PATH"], "HOME": tmp, "TERM": "dumb"}

            def check(profile):
                return subprocess.run(
                    [str(self.repo_root / "bootstrap.sh"), "--check"],
                    cwd=self.repo_root,
                    env={**base_env, "SANDBOX_PROFILE": str(profile)},
                    capture_output=True,
                    text=True,
                ).stdout

            output = check(old_copy)
            self.assertIn(f"Loaded an old profile copy: {old_copy}", output)
            self.assertIn("Switch from your old profile copy: source ./sandbox_activate.sh", output)

            output = check(self.repo_root / "sandbox_activate.sh")
            self.assertIn("[OK]      Activation script:", output)
            self.assertNotIn("old profile copy", output)


    def test_model_sources_are_pinned_to_commits(self):
        self.assertNotIn("submodule update --remote", self.model_script)
        self.assertNotIn("pull --ff-only", self.model_script)
        self.assertNotIn("clone_or_update", self.model_script)

        for name in (
            "NGEN",
            "NOM",
            "CFE",
            "PET",
            "SFT",
            "SMP",
            "CASAM",
            "SNOW17",
            "SACSMA",
        ):
            with self.subTest(component=name):
                self.assertRegex(
                    self.model_script,
                    rf'readonly {name}_COMMIT="[0-9a-f]{{40}}"',
                )

        self.assertEqual(
            self.model_script.count("checkout_pinned_submodule \"extern/$model/$model\""),
            3,
        )
        for name in ("CASAM", "SNOW17", "SACSMA"):
            with self.subTest(model=name):
                self.assertIn(
                    f'clone_pinned "${name}_REPOSITORY" "extern/$model/$model"',
                    self.model_script,
                )

    def test_pinned_clone_helper_checks_out_and_protects_commits(self):
        helpers = re.search(
            r"^require_clean_checkout\(\).*?(?=^# Clone ngen or restore)",
            self.model_script,
            flags=re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(helpers)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "helpers.sh").write_text(helpers.group(0))
            git_env = dict(
                os.environ,
                GIT_AUTHOR_NAME="test",
                GIT_AUTHOR_EMAIL="test@example.com",
                GIT_COMMITTER_NAME="test",
                GIT_COMMITTER_EMAIL="test@example.com",
            )

            def git(*args, cwd=root):
                return subprocess.run(
                    ["git", *args],
                    cwd=cwd,
                    env=git_env,
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

            upstream = root / "upstream"
            upstream.mkdir()
            git("init", "-q", cwd=upstream)
            (upstream / "model.txt").write_text("first\n")
            git("add", "model.txt", cwd=upstream)
            git("commit", "-q", "-m", "first", cwd=upstream)
            first = git("rev-parse", "HEAD", cwd=upstream)
            (upstream / "model.txt").write_text("second\n")
            git("commit", "-q", "-am", "second", cwd=upstream)
            second = git("rev-parse", "HEAD", cwd=upstream)

            def clone_pinned(commit):
                return subprocess.run(
                    [
                        "bash",
                        "-c",
                        'source helpers.sh && clone_pinned "$1" model "$2" demo',
                        "_",
                        f"file://{upstream}",
                        commit,
                    ],
                    cwd=root,
                    env=git_env,
                    capture_output=True,
                    text=True,
                )

            result = clone_pinned(first)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git("rev-parse", "HEAD", cwd=root / "model"), first)
            self.assertEqual(git("rev-parse", "--is-shallow-repository", cwd=root / "model"), "true")
            self.assertEqual(git("rev-list", "--count", "HEAD", cwd=root / "model"), "1")
            self.assertNotIn(second, git("rev-list", "--all", cwd=root / "model"))

            (root / "model" / "cmake_build").mkdir()
            result = clone_pinned(second)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git("rev-parse", "HEAD", cwd=root / "model"), second)
            self.assertEqual(git("rev-list", "--count", "HEAD", cwd=root / "model"), "1")

            (root / "model" / "model.txt").write_text("local edit\n")
            result = clone_pinned(first)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("contains local changes", result.stdout)
            self.assertEqual(git("rev-parse", "HEAD", cwd=root / "model"), second)
            git("add", "model.txt", cwd=root / "model")
            result = clone_pinned(first)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("contains local changes", result.stdout)
            self.assertEqual(git("rev-parse", "HEAD", cwd=root / "model"), second)

            # A pre-existing full clone stays full when a new pin must be fetched.
            git("clone", "-q", f"file://{upstream}", str(root / "full"))
            (upstream / "model.txt").write_text("third\n")
            git("commit", "-q", "-am", "third", cwd=upstream)
            third = git("rev-parse", "HEAD", cwd=upstream)
            result = subprocess.run(
                ["bash", "-c", 'source helpers.sh && clone_pinned "$1" full "$2" demo',
                 "_", f"file://{upstream}", third],
                cwd=root, env=git_env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(git("rev-parse", "HEAD", cwd=root / "full"), third)
            self.assertEqual(git("rev-parse", "--is-shallow-repository", cwd=root / "full"), "false")
            self.assertEqual(git("rev-list", "--count", "HEAD", cwd=root / "full"), "3")
            result = subprocess.run(
                ["bash", "-c", 'source helpers.sh && clone_pinned "$1" full "$2" demo',
                 "_", f"file://{upstream}", "0" * 40],
                cwd=root, env=git_env, capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(git("rev-parse", "HEAD", cwd=root / "full"), third)

    def test_r_github_packages_are_pinned_to_commits(self):
        r_script = (
            self.repo_root / "src" / "sandbox_subset" / "install_load_libs.R"
        ).read_text()

        for repo in ("owp-spatial/hfsubsetR", "mikejohnson51/zonal"):
            with self.subTest(repo=repo):
                self.assertRegex(
                    r_script,
                    rf'"{re.escape(repo)}"\s*=\s*"[0-9a-f]{{40}}"',
                )
        install_calls = re.findall(r"remotes::install_github\((.*?)\)", r_script, re.DOTALL)
        self.assertTrue(install_calls)
        for call in install_calls:
            with self.subTest(call=call.strip()):
                self.assertIn("ref = ", call)

    def test_r_packages_get_more_than_the_default_60_seconds_to_download(self):
        r_script = (
            self.repo_root / "src" / "sandbox_subset" / "install_load_libs.R"
        ).read_text()

        limit = r_script.index('options(timeout = max(600, getOption("timeout")))')
        self.assertLess(limit, r_script.index("install.packages("))
        self.assertLess(limit, r_script.index("remotes::install_github("))

    def test_pixi_manifest_defines_locked_environments(self):
        try:
            import tomllib
        except ModuleNotFoundError:  # Python < 3.11; the Sandbox env uses 3.11
            self.skipTest("tomllib requires Python 3.11 or newer")

        manifest = tomllib.loads((self.repo_root / "pixi.toml").read_text())
        environments = manifest["environments"]
        self.assertEqual(
            set(environments), {"container", "launcher", "sandbox", "forcing", "subset"}
        )
        for name in environments:
            with self.subTest(environment=name):
                self.assertTrue(environments[name]["no-default-feature"])

        mapping = manifest["workspace"]["conda-pypi-map"]["conda-forge"]
        self.assertEqual(mapping["mapping-mode"], "replace")
        self.assertTrue((self.repo_root / mapping["location"]).is_file())

        lock = (self.repo_root / "pixi.lock").read_text()
        for name in environments:
            with self.subTest(locked_environment=name):
                self.assertRegex(lock, rf"(?m)^  {name}:$")

    def test_build_scripts_install_locked_pixi_environments(self):
        self.assertIn(
            'source "$SANDBOX_DIR/scripts/bootstrap/pixi_envs.sh"', self.script
        )
        self.assertIn(
            'install_pixi_environment "$pixi_bin" sandbox "$SANDBOX_ENV"',
            self.script,
        )
        self.assertIn(
            'install_pixi_environment "$pixi_bin" forcing "$FORCING_ENV"',
            self.script,
        )
        self.assertIn(
            'install_pixi_environment "$PIXI_BIN" subset "$SUBSET_ENV"',
            self.subset_script,
        )
        helpers = (
            self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"
        ).read_text()
        self.assertIn("--locked", helpers)
        self.assertIn("$SANDBOX_BUILD_DIR/pixi_envs", helpers)
        self.assertIn("$SANDBOX_BUILD_DIR/pixi_cache", helpers)

    def _install_with_slow_pixi(self, root, install, **options):
        """Install an environment with a stand-in pixi whose `install` runs ``install``."""
        checkout, build = root / "checkout", root / "build"
        (checkout / ".pixi").mkdir(parents=True)
        (checkout / ".pixi" / "config.toml").write_text("detached-environments = true\n")
        prefix = build / "pixi_envs" / "envs" / "sandbox"
        prefix.mkdir(parents=True)
        pixi = root / "pixi"
        pixi.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            f"    install) {install} ;;\n"
            f'    run) echo "{prefix}" ;;\n'
            "esac\n"
        )
        pixi.chmod(0o755)
        helpers = self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"
        return subprocess.Popen(
            [
                "bash", "-c",
                'set -e; source "$1"; install_pixi_environment "$2" sandbox "$3"; echo done',
                "_", str(helpers), str(pixi), str(build / "venv" / "sandbox"),
            ],
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(root),
                "SANDBOX_DIR": str(checkout),
                "SANDBOX_BUILD_DIR": str(build),
                "SANDBOX_PROGRESS_SECONDS": "1",
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            **options,
        )

    def test_pixi_install_reports_progress_when_its_output_is_saved(self):
        # pixi shows no progress bars without a terminal (./bootstrap.sh --all).
        with tempfile.TemporaryDirectory() as tmp:
            process = self._install_with_slow_pixi(
                Path(tmp),
                'sleep 1; mkdir -p "$PIXI_CACHE_DIR"; '
                'dd if=/dev/zero of="$PIXI_CACHE_DIR/package" bs=1000000 count=5 2>/dev/null; '
                "sleep 3",
            )
            output = process.communicate(timeout=30)[0]

            self.assertEqual(process.returncode, 0, output)
            self.assertRegex(
                output,
                r"Still installing sandbox: 0 min \d+ s, [45] MB added to the package cache",
            )
            self.assertEqual(output.count("A first install downloads its packages"), 1)
            self.assertTrue(output.endswith("done\n"), output)
            self.assertNotIn("Terminated", output)

    def test_quick_pixi_install_reports_no_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = self._install_with_slow_pixi(Path(tmp), "true")
            output = process.communicate(timeout=30)[0]

            self.assertEqual(process.returncode, 0, output)
            self.assertNotIn("Still installing", output)
            self.assertNotIn("Terminated", output)

    def test_pixi_retries_interrupted_download_then_links_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = self._install_with_slow_pixi(
                Path(tmp),
                'echo "$@" >> "$HOME/attempts"; '
                'if [ ! -f "$HOME/retry" ]; then touch "$HOME/retry"; '
                'echo "stream error received: unexpected internal error encountered" >&2; exit 1; fi',
            )
            output = process.communicate(timeout=30)[0]
            attempts = (Path(tmp) / "attempts").read_text().splitlines()
            self.assertEqual(process.returncode, 0, output)
            self.assertEqual(len(attempts), 2)
            self.assertEqual(attempts[0], attempts[1])
            self.assertIn("--locked", attempts[1])
            self.assertTrue((Path(tmp) / "build/venv/sandbox").is_symlink())

    def test_pixi_stops_after_three_download_attempts(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = self._install_with_slow_pixi(
                Path(tmp), "echo 'HTTP status server error (503 Service Unavailable)' >&2; exit 1"
            )
            output = process.communicate(timeout=30)[0]
            self.assertNotEqual(process.returncode, 0, output)
            self.assertEqual(output.count("503 Service Unavailable"), 3)
            self.assertEqual(output.count("Retrying in 5 seconds"), 2)
            self.assertNotIn("done", output)

    def test_failed_pixi_install_still_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            process = self._install_with_slow_pixi(
                Path(tmp), "sleep 2; echo 'lockfile is out of date' >&2; exit 3"
            )
            output = process.communicate(timeout=30)[0]

            self.assertNotEqual(process.returncode, 0, output)
            self.assertEqual(output.count("lockfile is out of date"), 1)
            self.assertNotIn("Retrying", output)
            self.assertNotIn("done", output)

    def test_interrupted_pixi_install_stops_reporting(self):
        # Ctrl+C reaches every process of the build. The progress lines, which run
        # in the background, must stop too: the output closes when all have ended.
        with tempfile.TemporaryDirectory() as tmp:
            process = self._install_with_slow_pixi(
                Path(tmp), "exec sleep 60", start_new_session=True,
                # Ctrl+C is ignored when the tests themselves run in the background.
                preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
            )
            time.sleep(2.5)
            os.killpg(process.pid, signal.SIGINT)
            output = process.communicate(timeout=15)[0]

            self.assertNotEqual(process.returncode, 0, output)
            self.assertIn("Still installing sandbox", output)

    def test_concurrent_builds_keep_their_own_pixi_environments(self):
        # Two builds with separate build folders (GCC and Intel) set up their
        # environments at the same time from one checkout. A stand-in pixi
        # places environments the way pixi does: a path in the checkout's
        # .pixi/config.toml wins, and with `true` the folder comes from
        # PIXI_CACHE_DETACHED_ENVIRONMENTS_DIR. The second build starts while
        # the first is still installing.
        helpers = self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout = root / "checkout"
            (checkout / ".pixi").mkdir(parents=True)
            # Left by an earlier build that wrote its own folder here.
            (checkout / ".pixi" / "config.toml").write_text(
                'detached-environments = "/old/build/pixi_envs"\n'
            )
            pixi = root / "bin" / "pixi"
            pixi.parent.mkdir()
            pixi.write_text(
                "#!/bin/sh\n"
                'config="$SANDBOX_DIR/.pixi/config.toml"\n'
                "destination() {\n"
                "    value=$(sed -n 's/^detached-environments = //p' \"$config\")\n"
                '    case "$value" in\n'
                '        true) printf "%s\\n" "$PIXI_CACHE_DETACHED_ENVIRONMENTS_DIR" ;;\n'
                "        *) printf '%s\\n' \"$value\" | tr -d '\"' ;;\n"
                "    esac\n"
                "}\n"
                'case "$1" in\n'
                "    config)\n"
                '        if [ "$5" = true ]; then value=true; else value="\\"$5\\""; fi\n'
                '        printf "detached-environments = %s\\n" "$value" > "$config" ;;\n'
                '    install) mkdir -p "$(destination)/sbx/envs/$6"; sleep 1 ;;\n'
                '    run) printf "%s\\n" "$(destination)/sbx/envs/$6" ;;\n'
                "esac\n"
            )
            pixi.chmod(0o755)

            def setup(build):
                return subprocess.Popen(
                    [
                        "bash", "-c",
                        'source "$1" && install_pixi_environment "$2" sandbox "$3"',
                        "_", str(helpers), str(pixi), str(build / "venv" / "sandbox"),
                    ],
                    env={
                        "PATH": "/usr/bin:/bin",
                        "HOME": str(root),
                        "SANDBOX_DIR": str(checkout),
                        "SANDBOX_BUILD_DIR": str(build),
                    },
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )

            gcc, intel = root / "build" / "gcc", root / "build" / "intel"
            first = setup(gcc)
            time.sleep(0.3)
            second = setup(intel)
            outputs = [process.communicate(timeout=30)[0] for process in (first, second)]

            for process, output in zip((first, second), outputs):
                self.assertEqual(process.returncode, 0, output)
            for build in (gcc, intel):
                with self.subTest(build=build.name):
                    self.assertEqual(
                        os.readlink(build / "venv" / "sandbox"),
                        str(build / "pixi_envs" / "sbx" / "envs" / "sandbox"),
                    )
            self.assertEqual(
                (checkout / ".pixi" / "config.toml").read_text(),
                "detached-environments = true\n",
            )

    def test_pixi_link_moves_previous_environment_aside(self):
        helpers = self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "envs" / "first"
            second = root / "envs" / "second"
            first.mkdir(parents=True)
            second.mkdir(parents=True)
            link = root / "venv" / "sandbox"
            link.mkdir(parents=True)
            (link / "MARKER").write_text("previous environment\n")

            def link_to(prefix):
                return subprocess.run(
                    [
                        "bash",
                        "-c",
                        'source "$1" && link_pixi_environment "$2" "$3"',
                        "_",
                        str(helpers),
                        str(prefix),
                        str(link),
                    ],
                    capture_output=True,
                    text=True,
                )

            result = link_to(first)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), first.resolve())
            backups = list(link.parent.glob("sandbox.pre-pixi.*"))
            self.assertEqual(len(backups), 1)
            self.assertTrue((backups[0] / "MARKER").is_file())

            result = link_to(second)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(link.resolve(), second.resolve())
            self.assertEqual(len(list(link.parent.glob("sandbox.pre-pixi.*"))), 1)

    def test_profile_activates_pixi_environment_without_conda(self):
        self.assertIn('if [ -f "$SANDBOX_ENV/conda-meta/pixi" ]; then', self.profile)
        self.assertIn('export CONDA_PREFIX="$SANDBOX_ENV"', self.profile)
        self.assertIn(
            'EXPECTED_ENV=$(realpath "$SANDBOX_ENV"', self.model_script
        )


    # ------------------------------------------------------------------
    # Build records: skip what is up to date, rebuild what changed
    # ------------------------------------------------------------------
    def _records(self, script, build_dir, **extra):
        """Run bash with build_records.sh sourced; return the completed process."""
        helpers = self.repo_root / "scripts" / "bootstrap" / "build_records.sh"
        env = {"PATH": os.environ["PATH"], "HOME": str(build_dir), "SANDBOX_BUILD_DIR": str(build_dir), **extra}
        return subprocess.run(
            ["bash", "-c", f'source "$1"\n{script}', "_", str(helpers)],
            env=env, capture_output=True, text=True,
        )

    def test_component_needs_build_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp)
            decide = 'component_needs_build demo Demo "$EXPECTED" "$BUILT"; echo "status=$?"'

            def run(built, expected="commit=a\nCC=x", **extra):
                return self._records(
                    f'EXPECTED="$(printf "{expected}")"; BUILT={built}; {decide}', build, **extra
                ).stdout

            self.assertIn("Demo: not built yet; building", run("no"))
            self.assertIn("status=0", run("no"))
            self.assertIn("no build record yet; rebuilding once", run("yes"))

            self._records('write_build_record demo "$(printf "commit=a\\nCC=x")"', build)
            output = run("yes")
            self.assertIn("Demo is up to date; skipping. Use --rebuild to build it again.", output)
            self.assertIn("status=1", output)

            output = run("yes", expected="commit=b\nCC=x")
            self.assertIn("Demo: commit changed since it was built; rebuilding", output)
            self.assertIn("status=0", output)

            output = run("yes", SANDBOX_REBUILD="true")
            self.assertIn("Demo: rebuilding (--rebuild)", output)
            self.assertIn("status=0", output)

    def test_compiler_fingerprint_follows_the_compilers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, version in (("cc-12", "gcc 12.3.0"), ("cc-13", "gcc 13.2.0")):
                tool = root / name
                tool.write_text(f"#!/bin/sh\necho '{version}'\n")
                tool.chmod(0o755)
            first = self._records("compiler_fingerprint", root, CC=str(root / "cc-12")).stdout
            second = self._records("compiler_fingerprint", root, CC=str(root / "cc-13")).stdout
            self.assertIn(f"CC={root / 'cc-12'} | gcc 12.3.0", first)
            self.assertNotEqual(first, second)

    def test_existing_build_is_adopted_only_at_pinned_commit_with_same_compilers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout = root / "model"
            checkout.mkdir()
            git = ["git", "-C", str(checkout), "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run(git[:3] + ["init", "-q"], check=True)
            subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "x"], check=True)
            head = subprocess.run(
                git[:3] + ["rev-parse", "HEAD"], capture_output=True, text=True, check=True
            ).stdout.strip()
            cc = root / "mpicc"
            cc.write_text("#!/bin/sh\necho 'gcc 12'\n")
            cc.chmod(0o755)
            build = checkout / "cmake_build"
            build.mkdir()
            (build / "CMakeCache.txt").write_text(f"CMAKE_C_COMPILER:FILEPATH={cc}\n")

            def adopt(commit, compiler):
                return self._records(
                    f'adopt_existing_build models/x x "commit={commit}" "{checkout}" "{commit}" "{build}"; '
                    'echo "status=$?"',
                    root / "records", CC=str(compiler),
                )

            self.assertIn("status=1", adopt("0" * 40, cc).stdout)          # not at the pinned commit
            other = root / "other-cc"
            other.write_text("#!/bin/sh\necho 'gcc 13'\n")
            other.chmod(0o755)
            self.assertIn("status=1", adopt(head, other).stdout)           # built with other compilers
            result = adopt(head, cc)
            self.assertIn("x is already built at its pinned commit; recorded it and skipping.", result.stdout)
            self.assertIn("status=0", result.stdout)
            self.assertEqual(
                (root / "records" / ".build_records" / "models" / "x").read_text(), f"commit={head}\n"
            )
            self.assertIn("status=1", adopt(head, cc).stdout)              # a record exists now

    def test_ngen_without_a_record_is_rebuilt_once(self):
        # ngen embeds the Sandbox Python, so an existing build without a
        # record is not adopted like the models are.
        script = (self.repo_root / "scripts" / "bootstrap" / "build_models.sh").read_text()
        build_ngen = script[script.index("build_ngen()"):script.index("build_troute()")]
        self.assertNotIn("adopt_existing_build", build_ngen)
        self.assertIn("adopt_existing_build", script[script.index("build_models() {"):])

    def _fake_ngen_build(self, root):
        """A build folder with an ngen executable, and an activated fake Sandbox env."""
        build = root / "build"
        ngen = build / "ngen" / "cmake_build"
        ngen.mkdir(parents=True)
        (ngen / "ngen").write_text("#!/bin/sh\n")
        (ngen / "ngen").chmod(0o755)
        env_dir = build / "venv" / "sandbox"
        (env_dir / "bin").mkdir(parents=True)
        self._fake_env_python(env_dir)
        return build, env_dir

    def _fake_env_python(self, env_dir):
        """A Sandbox env python that reports FAKE_PYTHON and FAKE_NUMPY versions;
        t-route is not importable."""
        (env_dir / "bin").mkdir(parents=True, exist_ok=True)
        python = env_dir / "bin" / "python"
        python.write_text(
            "#!/bin/sh\n"
            'case "$2" in\n'
            "  *nwm_routing*) exit 1 ;;\n"
            '  *numpy*) echo "${FAKE_NUMPY:-1}" ;;\n'
            '  *version_info*) echo "${FAKE_PYTHON:-3.11}" ;;\n'
            "esac\n"
        )
        python.chmod(0o755)

    def _ngen_record(self, script, build, env_dir):
        """The ngen record that build_models.sh expects for this fake build."""
        ngen_commit = re.search(r'NGEN_COMMIT="([0-9a-f]+)"', script.read_text()).group(1)
        compilers = self._records("compiler_fingerprint", build).stdout.rstrip("\n")
        python = self._records("python_fingerprint", build, SANDBOX_ENV=str(env_dir)).stdout.rstrip("\n")
        return ngen_commit, (
            f"recipe=1\ncommit={ngen_commit}\nnetcdf_root=\nboost_root=\n{compilers}\n{python}\n"
        )

    def test_build_status_reports_each_component(self):
        script = self.repo_root / "scripts" / "bootstrap" / "build_models.sh"
        with tempfile.TemporaryDirectory() as tmp:
            build, env_dir = self._fake_ngen_build(Path(tmp))
            env = {
                "PATH": os.environ["PATH"], "HOME": tmp, "STATUS": "ON",
                "SANDBOX_DIR": str(self.repo_root), "SANDBOX_BUILD_DIR": str(build),
                "NGEN_DIR": str(build / "ngen"), "SANDBOX_ENV": str(env_dir),
            }
            output = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True).stdout
            self.assertIn("OK\tngen: built; the next ./bootstrap.sh --ngen rebuilds it once to record it", output)
            self.assertIn("WARN\tmodels: not built yet (./bootstrap.sh --models)", output)
            self.assertNotIn("cfe", output)
            self.assertIn("WARN\tt-route: not built yet (./bootstrap.sh --troute)", output)

            # A record that matches: up to date. A different pinned commit: out of date.
            record = build / ".build_records" / "ngen"
            record.parent.mkdir()
            ngen_commit, text = self._ngen_record(script, build, env_dir)
            record.write_text(text)
            output = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True).stdout
            self.assertIn("OK\tngen: up to date", output)

            # ngen embeds the Sandbox Python: a new Python or NumPy version makes it out of date.
            output = subprocess.run(
                ["bash", str(script)], env={**env, "FAKE_PYTHON": "3.12"}, capture_output=True, text=True
            ).stdout
            self.assertIn("WARN\tngen: out of date, python changed (./bootstrap.sh --ngen)", output)
            output = subprocess.run(
                ["bash", str(script)], env={**env, "FAKE_NUMPY": "2"}, capture_output=True, text=True
            ).stdout
            self.assertIn("WARN\tngen: out of date, numpy changed (./bootstrap.sh --ngen)", output)

            record.write_text(record.read_text().replace(ngen_commit, "0" * 40))
            output = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True).stdout
            self.assertIn("WARN\tngen: out of date, commit changed (./bootstrap.sh --ngen)", output)

    def test_up_to_date_ngen_is_skipped_unless_rebuild(self):
        script = self.repo_root / "scripts" / "bootstrap" / "build_models.sh"
        with tempfile.TemporaryDirectory() as tmp:
            build, env_dir = self._fake_ngen_build(Path(tmp))
            record = build / ".build_records" / "ngen"
            record.parent.mkdir()
            record.write_text(self._ngen_record(script, build, env_dir)[1])
            env = {
                "PATH": os.environ["PATH"], "HOME": tmp,
                "SANDBOX_DIR": str(self.repo_root), "SANDBOX_BUILD_DIR": str(build),
                "NGEN_DIR": str(build / "ngen"), "SANDBOX_ENV": str(env_dir),
                "CONDA_PREFIX": str(env_dir),
            }
            result = subprocess.run(
                ["bash", str(script), "NGEN=ON"], env=env, capture_output=True, text=True
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("ngen is up to date; skipping. Use --rebuild to build it again.", result.stdout)
            self.assertNotIn("Checking out pinned ngen commit", result.stdout)

    def test_checking_out_ngen_forgets_its_submodule_models(self):
        # Checking out ngen moves the models in its submodules to ngen's own
        # commits (and its build rebuilds some there), so their records go and
        # the models step builds them again at their pinned commits.
        script = (self.repo_root / "scripts" / "bootstrap" / "build_models.sh").read_text()
        submodule_models = re.search(r'NGEN_SUBMODULE_MODELS="([^"]+)"', script).group(1).split()
        self.assertEqual(
            submodule_models,
            ["noah-owp-modular", "cfe", "evapotranspiration", "SoilFreezeThaw", "SoilMoistureProfiles"],
        )
        build_ngen = script[script.index("build_ngen()"):script.index("build_troute()")]
        checkout = build_ngen.index('checkout_pinned_ngen "ngen"')
        forget = build_ngen.index('remove_build_record "models/$model"')
        self.assertLess(checkout, forget)
        self.assertLess(forget, build_ngen.index("cmake -DCMAKE_BUILD_TYPE"))
        self.assertIn("Build them again at their pinned versions: ./bootstrap.sh --models", script)

    def test_build_status_warns_about_a_model_off_its_pinned_commit(self):
        script = self.repo_root / "scripts" / "bootstrap" / "build_models.sh"
        pinned = re.search(r'CFE_COMMIT="([0-9a-f]+)"', script.read_text()).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            build, env_dir = self._fake_ngen_build(Path(tmp))
            cfe = build / "ngen" / "extern" / "cfe" / "cfe"
            (cfe / "cmake_build").mkdir(parents=True)
            (cfe / "cmake_build" / "libcfebmi.dylib").write_text("")
            git = ["git", "-C", str(cfe), "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run(["git", "init", "-q", str(cfe)], check=True)
            subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "ngen's cfe"], check=True)
            env = {
                "PATH": os.environ["PATH"], "HOME": tmp, "STATUS": "ON",
                "SANDBOX_DIR": str(self.repo_root), "SANDBOX_BUILD_DIR": str(build),
                "NGEN_DIR": str(build / "ngen"), "SANDBOX_ENV": str(env_dir),
            }
            output = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True).stdout
            self.assertIn("WARN\tcfe: not at its pinned commit (./bootstrap.sh --models)", output)

            # At its pinned commit, an unrecorded build is adopted by the next --models:
            # pin CFE to the checkout's commit in a copy of the scripts.
            head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            self.assertNotEqual(head, pinned)
            copy = Path(tmp) / "bootstrap"
            copy.mkdir()
            for name in ("build_models.sh", "build_records.sh"):
                text = (script.parent / name).read_text()
                (copy / name).write_text(text.replace(pinned, head))
            output = subprocess.run(
                ["bash", str(copy / "build_models.sh")], env=env, capture_output=True, text=True
            ).stdout
            self.assertIn("OK\tcfe: built (recorded at the next ./bootstrap.sh --models)", output)

    def test_bootstrap_offers_rebuild_and_reports_build_status(self):
        bootstrap = (self.repo_root / "bootstrap.sh").read_text()
        self.assertIn("--rebuild) BUILD_REBUILD=true", bootstrap)
        self.assertIn('REBUILD="$BUILD_REBUILD"', bootstrap)
        self.assertIn('export SANDBOX_REBUILD="$BUILD_REBUILD"', bootstrap)
        self.assertIn('echo "Build Status"', bootstrap)
        usage = subprocess.run(
            ["bash", str(self.repo_root / "bootstrap.sh"), "--help"], capture_output=True, text=True
        ).stdout
        self.assertIn("--rebuild   Build the requested components even when they are up to date", usage)

    def _bin_dir_without_python(self, root, source_dirs=("/usr/local/bin", "/usr/bin", "/bin")):
        """A PATH directory with the usual system tools but no Python, conda, or pixi."""
        bin_dir = root / "system-bin"
        bin_dir.mkdir()
        excluded = ("python", "pydoc", "pip", "conda", "mamba", "pixi")
        for source_dir in source_dirs:
            source = Path(source_dir)
            if not source.is_dir():
                continue
            for tool in source.iterdir():
                # lexists, not exists: a link to a broken system link (such as
                # grub-ntldr-img on GitHub's Ubuntu runners) must count as present
                # when /bin and /usr/bin are the same folder.
                if tool.name.startswith(excluded) or os.path.lexists(bin_dir / tool.name):
                    continue
                (bin_dir / tool.name).symlink_to(tool)
        return bin_dir

    def test_bin_dir_helper_handles_broken_links_in_merged_bin_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usr_bin = root / "usr-bin"
            usr_bin.mkdir()
            (usr_bin / "broken-tool").symlink_to(root / "missing")
            (usr_bin / "python3").write_text("")
            merged_bin = root / "bin"
            merged_bin.symlink_to(usr_bin)  # like /bin -> /usr/bin
            bin_dir = self._bin_dir_without_python(root, source_dirs=(usr_bin, merged_bin))
            self.assertEqual(sorted(p.name for p in bin_dir.iterdir()), ["broken-tool"])

    def _fake_uname(self, directory, system, machine):
        """A directory with a uname that reports another system and machine."""
        directory.mkdir(parents=True, exist_ok=True)
        uname = directory / "uname"
        uname.write_text(
            "#!/bin/sh\n"
            f'case "$1" in -s) echo {system} ;; -m) echo {machine} ;; *) exec /usr/bin/uname "$@" ;; esac\n'
        )
        uname.chmod(0o755)
        return directory

    def test_install_pixi_downloads_checks_and_installs_into_build_folder(self):
        helpers = self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"
        self.assertIn('SANDBOX_PIXI_VERSION="0.87.0"', helpers.read_text())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = self._bin_dir_without_python(root)
            # A release archive holding a fake pixi, and a curl that "downloads" it.
            release = root / "release"
            self._fake_pixi(release)
            archive = root / "pixi.tar.gz"
            subprocess.run(["tar", "-czf", str(archive), "-C", str(release), "pixi"], check=True)
            digest = subprocess.run(
                ["sha256sum", str(archive)], capture_output=True, text=True, check=True
            ).stdout.split()[0]
            fake_net = root / "fake-net"
            fake_net.mkdir()
            curl = fake_net / "curl"
            curl.write_text(
                "#!/bin/sh\n"
                'while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift ;; esac; shift; done\n'
                f'cp "{archive}" "$out"\n'
            )
            curl.chmod(0o755)

            def install(checksum):
                build = root / f"build-{checksum[:6]}"
                script = (
                    'source "$1" && checksum="$2" && '
                    'pixi_release() { echo "x86_64-unknown-linux-musl $checksum"; } '
                    "&& install_pixi"
                )
                result = subprocess.run(
                    ["bash", "-c", script, "_", str(helpers), checksum],
                    env={"PATH": f"{fake_net}:{bin_dir}", "HOME": str(root / "home"),
                         "SANDBOX_BUILD_DIR": str(build)},
                    capture_output=True, text=True,
                )
                return result, build

            result, build = install(digest)
            self.assertEqual(result.returncode, 0, result.stderr)
            installed = build / "pixi" / "bin" / "pixi"
            self.assertEqual(result.stdout.strip(), str(installed))
            self.assertTrue(os.access(installed, os.X_OK))
            self.assertIn("Installing pixi 0.87.0 into", result.stderr)
            self.assertEqual(sorted(p.name for p in (build / "pixi").iterdir()), ["bin"])

            result, build = install("0" * 64)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("does not match its published checksum", result.stderr)
            self.assertFalse((build / "pixi" / "bin" / "pixi").exists())
            self.assertEqual(sorted(p.name for p in (build / "pixi").iterdir()), ["bin"])

    def _fake_mac(self, directory, machine, version):
        """A directory with a uname and sw_vers that report a Mac and its macOS version."""
        self._fake_uname(directory, "Darwin", machine)
        sw_vers = directory / "sw_vers"
        sw_vers.write_text(f"#!/bin/sh\necho {version}\n")
        sw_vers.chmod(0o755)
        return directory

    def _fake_pixi(self, directory):
        directory.mkdir(parents=True)
        pixi = directory / "pixi"
        pixi.write_text("#!/bin/sh\necho 'pixi 0.85.0'\n")
        pixi.chmod(0o755)
        return pixi

    def test_find_pixi_checks_installer_locations(self):
        helpers = self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = self._bin_dir_without_python(root)
            home_pixi = self._fake_pixi(root / "home" / ".pixi" / "bin")
            custom_pixi = self._fake_pixi(root / "custom" / "bin")
            bin_dir_pixi = self._fake_pixi(root / "bindir")

            def find_pixi(**extra):
                env = {"PATH": str(bin_dir), "HOME": str(root / "home"), **extra}
                return subprocess.run(
                    ["bash", "-c", 'source "$1" && find_pixi', "_", str(helpers)],
                    env=env,
                    capture_output=True,
                    text=True,
                )

            self.assertEqual(find_pixi().stdout.strip(), str(home_pixi))
            build_pixi = self._fake_pixi(root / "build" / "pixi" / "bin")
            self.assertEqual(
                find_pixi(HOME=str(root / "no-home"), SANDBOX_BUILD_DIR=str(root / "build")).stdout.strip(),
                str(build_pixi),
            )
            self.assertEqual(
                find_pixi(PIXI_HOME=str(root / "custom")).stdout.strip(),
                str(custom_pixi),
            )
            self.assertEqual(
                find_pixi(
                    PIXI_HOME=str(root / "custom"), PIXI_BIN_DIR=str(root / "bindir")
                ).stdout.strip(),
                str(bin_dir_pixi),
            )

    def test_sandbox_env_tool_chooses_pixi_or_conda(self):
        helpers = self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = self._bin_dir_without_python(root)
            self._fake_pixi(root / "with-pixi" / ".pixi" / "bin")

            other_platform = self._fake_uname(root / "fake-arm-linux", "Linux", "aarch64")

            def tool(home, path=str(bin_dir), **extra):
                env = {"PATH": path, "HOME": str(root / home),
                       "SANDBOX_BUILD_DIR": str(root / "build"), **extra}
                return subprocess.run(
                    ["bash", "-c", 'source "$1" && sandbox_env_tool', "_", str(helpers)],
                    env=env, capture_output=True, text=True,
                )

            self.assertEqual(tool("with-pixi").stdout.strip(), "pixi")
            # No pixi yet: still pixi, which the build installs, on computers
            # that pixi.lock covers; conda on the others.
            self.assertEqual(
                tool("no-pixi", path=f"{self._fake_uname(root / 'fake-linux', 'Linux', 'x86_64')}:{bin_dir}").stdout.strip(),
                "pixi",
            )
            self.assertEqual(tool("no-pixi", path=f"{other_platform}:{bin_dir}").stdout.strip(), "conda")
            # An installed pixi does not change that: pixi.lock decides.
            for name, fake in (
                ("ARM Linux", other_platform),
                ("Intel Mac", self._fake_mac(root / "fake-intel-mac", "x86_64", "14.5")),
                ("macOS 13", self._fake_mac(root / "fake-mac-13", "arm64", "13.6")),
            ):
                with self.subTest(name=name):
                    self.assertEqual(tool("with-pixi", path=f"{fake}:{bin_dir}").stdout.strip(), "conda")
            apple_silicon = self._fake_mac(root / "fake-mac-14", "arm64", "14.5")
            self.assertEqual(tool("with-pixi", path=f"{apple_silicon}:{bin_dir}").stdout.strip(), "pixi")
            self.assertEqual(tool("with-pixi", SANDBOX_ENV_TOOL="conda").stdout.strip(), "conda")
            self.assertEqual(tool("no-pixi", SANDBOX_ENV_TOOL="pixi").stdout.strip(), "pixi")
            legacy = tool("no-pixi", SANDBOX_ENV_TOOL="legacy")
            self.assertNotEqual(legacy.returncode, 0)
            self.assertIn("SANDBOX_ENV_TOOL=legacy is no longer supported", legacy.stderr)
            self.assertIn("SANDBOX_ENV_TOOL=conda", legacy.stderr)
            other = tool("no-pixi", SANDBOX_ENV_TOOL="venv")
            self.assertNotEqual(other.returncode, 0)
            self.assertIn("must be auto, pixi, or conda", other.stderr)

    def test_install_hint_offers_curl_and_wget_without_editing_startup_files(self):
        helpers = (
            self.repo_root / "scripts" / "bootstrap" / "pixi_envs.sh"
        ).read_text()
        self.assertIn(
            "curl -fsSL https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash",
            helpers,
        )
        self.assertIn(
            "wget -qO- https://pixi.sh/install.sh | PIXI_NO_PATH_UPDATE=1 bash",
            helpers,
        )

    def test_check_reports_the_environment_build_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = self._bin_dir_without_python(root)
            self._fake_pixi(root / "pixi-home" / "bin")

            def check(**extra):
                env = {
                    "PATH": str(bin_dir),
                    "HOME": str(root / "home"),
                    "TERM": "dumb",
                    **extra,
                }
                return subprocess.run(
                    [str(self.repo_root / "bootstrap.sh"), "--check"],
                    cwd=self.repo_root,
                    env=env,
                    capture_output=True,
                    text=True,
                ).stdout

            output = check(PIXI_HOME=str(root / "pixi-home"))
            self.assertIn("Environment build tool: pixi (SANDBOX_ENV_TOOL=auto)", output)
            self.assertIn("[OK]      pixi: ", output)
            self.assertNotIn("conda not found", output)
            self.assertNotIn("Python >= 3.11", output)

            output = check(PATH=f"{self._fake_uname(root / 'fake-linux', 'Linux', 'x86_64')}:{bin_dir}")
            self.assertIn("Environment build tool: pixi (SANDBOX_ENV_TOOL=auto)", output)
            self.assertIn("pixi: not installed yet; ./bootstrap.sh --sandbox installs pixi 0.87.0 into", output)
            self.assertNotIn("conda not found", output)

            output = check(PATH=f"{self._fake_uname(root / 'fake-arm-linux', 'Linux', 'aarch64')}:{bin_dir}")
            self.assertIn("Environment build tool: conda (SANDBOX_ENV_TOOL=auto)", output)
            self.assertIn("pixi.lock has no environments for this computer", output)
            self.assertIn("conda not found; building without pixi requires conda", output)

            # pixi installed on a computer that pixi.lock does not cover
            arm_linux = self._fake_uname(root / "fake-arm-linux-3", "Linux", "aarch64")
            output = check(PATH=f"{arm_linux}:{bin_dir}", PIXI_HOME=str(root / "pixi-home"))
            self.assertIn("Environment build tool: conda (SANDBOX_ENV_TOOL=auto)", output)
            self.assertIn("pixi.lock has no environments for this computer; environments will be built with conda", output)
            output = check(
                SANDBOX_ENV_TOOL="pixi", PATH=f"{arm_linux}:{bin_dir}", PIXI_HOME=str(root / "pixi-home")
            )
            self.assertIn("Environment build tool: pixi (SANDBOX_ENV_TOOL=pixi)", output)
            self.assertIn("the locked pixi install may fail", output)

            output = check(SANDBOX_ENV_TOOL="conda", PIXI_HOME=str(root / "pixi-home"))
            self.assertIn("Environment build tool: conda (SANDBOX_ENV_TOOL=conda)", output)
            self.assertNotIn("pixi not found", output)

            output = check(
                SANDBOX_ENV_TOOL="pixi",
                PATH=f"{self._fake_uname(root / 'fake-arm-linux-2', 'Linux', 'aarch64')}:{bin_dir}",
            )
            self.assertIn("pixi not found, and Sandbox cannot install it on Linux aarch64", output)

            output = check(SANDBOX_ENV_TOOL="legacy")
            self.assertIn("SANDBOX_ENV_TOOL=legacy is not supported; use auto, pixi, or conda", output)

    def test_profile_adds_pixi_to_path_and_caches_on_build_storage(self):
        self.assertIn('"${PIXI_HOME:+$PIXI_HOME/bin}"', self.profile)
        self.assertIn('"$SANDBOX_BUILD_DIR/pixi/bin"', self.profile)
        self.assertIn(
            'export PIXI_CACHE_DIR="${PIXI_CACHE_DIR:-$SANDBOX_BUILD_DIR/pixi_cache}"',
            self.profile,
        )
        self.assertIn(
            'export PIXI_CACHE_DETACHED_ENVIRONMENTS_DIR="$SANDBOX_BUILD_DIR/pixi_envs"',
            self.profile,
        )


    def _fake_macos_path(self, root):
        """PATH with a uname that reports macOS (Darwin)."""
        fake_bin = root / "fake-macos"
        fake_bin.mkdir()
        uname = fake_bin / "uname"
        uname.write_text(
            '#!/bin/sh\nif [ "$1" = "-s" ]; then echo Darwin; else exec /usr/bin/uname "$@"; fi\n'
        )
        uname.chmod(0o755)
        return f"{fake_bin}:{os.environ['PATH']}"

    def test_subset_stops_on_macos_before_any_step_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PATH=self._fake_macos_path(Path(tmp)))

            result = subprocess.run(
                [str(self.repo_root / "bootstrap.sh"), "--sandbox", "--subset"],
                cwd=self.repo_root,
                env=env,
                capture_output=True,
                text=True,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 1)
            self.assertIn("./bootstrap.sh --subset is not supported on macOS.", output)
            self.assertIn('Rscript "$SANDBOX_DIR/src/sandbox_subset/install_load_libs.R" --install', output)
            self.assertIn("brew install --cask r-app", output)
            self.assertIn("RStudio:   open src/sandbox_subset/install_load_libs.R and click Source", output)
            self.assertIn("No steps were run.", output)
            self.assertNotIn("Building locked environments", output)
            self.assertNotIn("solving from YAML", output)

            result = subprocess.run(
                [str(self.repo_root / "scripts" / "bootstrap" / "build_venv_subset.sh")],
                cwd=self.repo_root,
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("not supported on macOS", result.stderr)

    def test_r_install_hints_point_macos_users_to_system_r(self):
        r_script = (
            self.repo_root / "src" / "sandbox_subset" / "install_load_libs.R"
        ).read_text()
        self.assertIn('install_hint <- if (os_type == "Darwin")', r_script)
        self.assertIn("in RStudio, open src/sandbox_subset/install_load_libs.R and click Source", r_script)

        install_doc = (self.repo_root / "docs" / "install_details.md").read_text()
        self.assertIn("brew install --cask r-app", install_doc)
        # RStudio does not inherit SANDBOX_DIR from the shell profile.
        self.assertNotIn('Sys.getenv("SANDBOX_DIR")', install_doc)
        self.assertNotIn('"  ./bootstrap.sh --subset\\n",\n      "or run', r_script)
        self.assertEqual(r_script.count("./bootstrap.sh --subset\\n"), 1)


if __name__ == "__main__":
    unittest.main()
