"""Container host setup and activation, without installing packages or a runtime."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml


REPO = Path(__file__).resolve().parents[1]


class ContainerSetupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        shutil.copytree(REPO / "scripts/bootstrap", self.repo / "scripts/bootstrap")
        for name in ("bootstrap.sh", "sandbox_activate.sh"):
            shutil.copy(REPO / name, self.repo / name)
        (self.repo / ".pixi").mkdir()
        (self.repo / ".pixi/config.toml").write_text("detached-environments = true\n")
        (self.repo / "sandbox_settings.sh").write_text("")
        self.tools = self.root / "tools"
        self.tools.mkdir()
        self.build = self.root / "build with spaces"
        self.prefix = self.root / "container-prefix"
        self.calls = self.root / "pixi-calls"
        self.env = {
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "HOME": str(self.root),
            "SANDBOX_BUILD_DIR": str(self.build),
            "TEST_PREFIX": str(self.prefix),
            "TEST_CALLS": str(self.calls),
        }
        self.tool("uname", '#!/bin/sh\ncase "$1" in -m) echo "${TEST_ARCH:-x86_64}" ;; *) echo Linux ;; esac\n')
        self.tool("apptainer", '#!/bin/sh\ncommand -v squashfuse\nprintf "cache=%s\\n" "$APPTAINER_CACHEDIR"\n')
        self.tool("pixi", '''#!/bin/sh
printf '%s\n' "$*" >> "$TEST_CALLS"
case "$*" in *"-e launcher"*) TEST_PREFIX="$TEST_PREFIX-launcher" ;; esac
case "$1" in
    install)
        [ "${TEST_INSTALL_FAIL:-0}" = 0 ] || exit 2
        mkdir -p "$TEST_PREFIX/bin"
        case "$TEST_PREFIX" in
            *-launcher) tools=python ;;
            *) tools="mksquashfs unsquashfs squashfuse" ;;
        esac
        for name in $tools; do
            printf '#!/bin/sh\nexit 0\n' > "$TEST_PREFIX/bin/$name"
            chmod +x "$TEST_PREFIX/bin/$name"
        done
        ;;
    run) printf '%s\n' "$TEST_PREFIX" ;;
esac
''')

    def tool(self, name, script):
        path = self.tools / name
        path.write_text(script)
        path.chmod(0o755)

    def shell(self, script, **env):
        return subprocess.run(
            ["bash", "-c", script], cwd=self.repo, env={**self.env, **env},
            capture_output=True, text=True,
        )

    def install(self):
        result = self.shell("./bootstrap.sh --container")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_installs_only_locked_host_helpers_and_launcher(self):
        self.install()
        calls = self.calls.read_text()
        self.assertIn("--locked -e container", calls)
        self.assertIn("--locked -e launcher", calls)
        self.assertNotIn("-e sandbox", calls)
        self.assertNotIn("-e forcing", calls)
        self.assertFalse((self.build / "venv/sandbox").exists())
        self.assertFalse((self.build / "ngen").exists())
        self.assertEqual((self.build / "venv/container").resolve(), self.prefix.resolve())

    def test_container_only_submit_uses_image_without_launcher_container(self):
        self.install()
        (self.repo / "src").symlink_to(REPO / "src")
        python = self.build / "venv/launcher/bin/python"
        python.write_text('#!/bin/sh\nexec "$TEST_PYTHON" "$@"\n')
        self.tool("sbatch", '#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/submission"\necho 1234\n')
        image = self.repo / "nextgen-sandbox.sif"
        image.write_bytes(bytes(32) + b"SIF_MAGIC")
        config = yaml.safe_load((REPO / "examples/tutorial/3_launcher/launcher_config.yaml").read_text())
        config["general"]["gages"] = {"option": "ids", "ids": ["02082950"]}
        config["forcings"].update(forcing_dir="forcing.nc", rechunk=False)
        config.pop("observations")
        (self.repo / "campaign.yaml").write_text(yaml.safe_dump(config))
        basin = self.repo / "input/02082950"
        basin.mkdir(parents=True)
        (basin / "gage.gpkg").touch()
        (self.repo / "forcing.nc").touch()
        result = self.shell(
            "source ./sandbox_activate.sh && sandbox-launcher --container submit --config campaign.yaml",
            TEST_PYTHON=sys.executable,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Launcher coordinator job ID: 1234", result.stdout)
        submission = (self.root / "submission").read_text().splitlines()
        self.assertTrue(submission[-2].endswith("submit_launcher.sh"))
        self.assertEqual(submission[-1], "--container")
        worker = (self.repo / "output/launcher/tutorial_worker.slurm").read_text()
        self.assertIn(str(image), worker)
        self.assertIn("--cleanenv", worker)

    def test_container_only_coordinator_uses_launcher_python(self):
        self.install()
        (self.repo / "campaign.yaml").touch()
        python = self.build / "venv/launcher/bin/python"
        python.write_text('#!/bin/sh\necho "$*"\n')
        script = REPO / "src/sandbox_workflow/launcher/submit_launcher.sh"
        result = self.shell(
            'bash "$COORDINATOR" --container', COORDINATOR=str(script), SLURM_JOB_ID="1234",
            SANDBOX_PROFILE=str(self.repo / "sandbox_activate.sh"),
            LAUNCHER_CONFIG=str(self.repo / "campaign.yaml"),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("sandbox_workflow.launcher.cli --container run --backend slurm --coordinator", result.stdout)

    def test_container_only_install_requires_explicit_flag(self):
        self.install()
        for command in ("sandbox --conf", "sandbox-launcher submit"):
            with self.subTest(command=command):
                result = self.shell(f"source ./sandbox_activate.sh && {command}")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--container", result.stderr)

    def test_activation_supplies_tools_and_storage_to_subprocesses(self):
        self.install()
        calls = self.calls.read_text()
        result = self.shell('source ./sandbox_activate.sh && bash -c "apptainer run image.sif"')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(self.build / "venv/container/bin/squashfuse"), result.stdout)
        self.assertIn(f"cache={self.build}/apptainer/cache", result.stdout)
        self.assertNotIn("Native installation or host launcher:", result.stdout)
        for runtime in ("apptainer", "singularity"):
            for folder in ("cache", "tmp"):
                self.assertTrue((self.build / runtime / folder).is_dir())
        self.assertEqual(self.calls.read_text(), calls)

    def test_preserves_site_cache_and_temporary_locations(self):
        self.install()
        locations = {name: str(self.root / name) for name in (
            "APPTAINER_CACHEDIR", "APPTAINER_TMPDIR",
            "SINGULARITY_CACHEDIR", "SINGULARITY_TMPDIR",
        )}
        result = self.shell('source ./sandbox_activate.sh && env', **locations)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name, value in locations.items():
            self.assertIn(f"{name}={value}", result.stdout)
            self.assertTrue(Path(value).is_dir())

    def test_container_only_command_mounts_project_and_forwards_arguments(self):
        self.install()
        (self.repo / "nextgen-sandbox.sif").touch()
        project = self.root / "my project"
        project.mkdir()
        config = project / "my config.yaml"
        config.touch()
        self.tool("apptainer", '''#!/bin/sh
test "$APPTAINERENV_API_USGS_PAT" = test-token || exit 2
printf '%s\\n' "$@"
exit 17
''')
        result = self.shell(
            'source ./sandbox_activate.sh >/dev/null && sandbox --container --conf -i "$CONFIG"',
            CONFIG=str(config), API_USGS_PAT="test-token", TMPDIR=str(self.tools),
        )
        self.assertEqual(result.returncode, 17, result.stdout + result.stderr)
        args = result.stdout.splitlines()
        self.assertEqual(args[:4], ["run", "--cleanenv", "--pwd", str(self.repo)])
        self.assertEqual(args[-5:], [str(self.repo / "nextgen-sandbox.sif"), "sandbox", "--conf", "-i", str(config)])
        self.assertNotIn("test-token", result.stdout)
        self.assertIn(f"SANDBOX_DATA_DIR={self.repo / 'data'}", args)
        self.assertIn(f"TMPDIR={self.tools}", args)
        self.assertEqual({args[i+1] for i, arg in enumerate(args) if arg == "--bind"},
                         {str(self.repo), str(project), str(self.repo / "data"), str(self.tools)})

    def test_container_plot_uses_bundled_script_and_preserves_config_order(self):
        self.install()
        image = self.repo / "nextgen-sandbox.sif"
        image.touch()
        project = self.root / "external project"
        project.mkdir()
        config = project / "my config.yaml"
        config.touch()
        self.tool("apptainer", '#!/bin/sh\nprintf "%s\\n" "$@"\n')
        result = self.shell(
            'source ./sandbox_activate.sh >/dev/null && '
            'sandbox --container plot "$CONFIG" lstm.yaml dhbv.yaml',
            CONFIG=str(config),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        args = result.stdout.splitlines()
        self.assertIn(str(project), args)
        self.assertEqual(args[-6:], [
            str(image), "python", "/opt/sandbox/examples/tutorial/plot_hydrograph.py",
            str(config), "lstm.yaml", "dhbv.yaml",
        ])

    def test_container_flag_requires_image_and_supports_singularity(self):
        (self.tools / "apptainer").rename(self.tools / "singularity")
        self.install()
        command = 'source ./sandbox_activate.sh >/dev/null && sandbox --container validate -i config.yaml'
        result = self.shell(command)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("nextgen-sandbox.sif", result.stderr)
        image = self.root / "custom image.sif"
        image.touch()
        self.tool("singularity", '#!/bin/sh\nprintf "%s\\n" "$@"\n')
        result = self.shell(command, SANDBOX_CONTAINER_IMAGE=str(image))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-5:], [str(image), "sandbox", "validate", "-i", "config.yaml"])

    def test_shell_without_the_runtime_module_says_to_activate(self):
        self.install()
        (self.repo / "nextgen-sandbox.sif").touch()
        activate = "/repo/sandbox_activate.sh'"
        # A new shell that inherits the variables and PATH, but not the module.
        lose_module = 'source ./sandbox_activate.sh >/dev/null && rm "$TOOLS/apptainer" && bash -c "$COMMAND"'
        result = self.shell(lose_module, TOOLS=str(self.tools), COMMAND="sandbox --container --run -i config.yaml")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not fully loaded in this shell", result.stderr)
        self.assertIn(activate, result.stderr)
        # A shell where the environment was never loaded.
        for name in ("sandbox", "sandbox-launcher"):
            with self.subTest(command=name):
                result = self.shell(f"scripts/bootstrap/container-cli/{name} --container --help", SANDBOX_BUILD_DIR="")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("not loaded in this shell", result.stderr)
                self.assertIn(activate, result.stderr)

    def test_activation_notes_mpirun_for_shells_that_lose_the_modules(self):
        show = 'set -euo pipefail; source ./sandbox_activate.sh >/dev/null; bash -c \'echo "mpirun=${SANDBOX_MPIRUN:-none}"\''
        path = f"{self.tools}:/usr/bin:/bin"
        if not shutil.which("mpirun", path=path):
            self.assertIn("mpirun=none", self.shell(show, SANDBOX_MPIRUN="/old/mpirun").stdout)
        self.tool("mpirun", "#!/bin/sh\n")
        for shell in filter(None, (shutil.which("bash"), shutil.which("zsh"))):
            with self.subTest(shell=shell):
                result = subprocess.run([shell, "-c", show], cwd=self.repo, env=self.env, capture_output=True, text=True)
                self.assertIn(f"mpirun={self.tools}/mpirun", result.stdout, result.stderr)

    @unittest.skipUnless(shutil.which("zsh"), "zsh is not installed")
    def test_zsh_activation_supplies_the_same_host_helpers(self):
        self.install()
        result = subprocess.run(
            [shutil.which("zsh"), "-c", 'source ./sandbox_activate.sh && apptainer run image.sif'],
            cwd=self.repo, env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(self.build / "venv/container/bin/squashfuse"), result.stdout)

    def test_repeated_activation_keeps_native_commands_and_container_helpers(self):
        self.install()
        native = self.build / "venv/sandbox"
        (native / "bin").mkdir(parents=True)
        (native / "conda-meta").mkdir()
        (native / "conda-meta/pixi").touch()
        for name in ("python", "sandbox", "sandbox-launcher"):
            (native / "bin" / name).symlink_to("/bin/sh")
        result = self.shell(
            'source ./sandbox_activate.sh >/dev/null && source ./sandbox_activate.sh >/dev/null && '
            'command -v sandbox && command -v sandbox-launcher && command -v squashfuse && printf "%s" "$PATH"'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        helper = self.build / "venv/container/bin"
        *commands, path = result.stdout.splitlines()
        self.assertEqual(commands, [str(native / "bin/sandbox"), str(native / "bin/sandbox-launcher"), str(helper / "squashfuse")])
        for directory in (native / "bin", helper):
            self.assertEqual(path.split(":").count(str(directory)), 1)

    def test_switching_builds_moves_default_storage_but_keeps_site_overrides(self):
        self.install()
        other = self.root / "another-build"
        (other / "venv").mkdir(parents=True)
        (other / "venv/container").symlink_to(self.prefix)
        override = str(self.root / "site-cache")
        result = self.shell(
            'source ./sandbox_activate.sh >/dev/null && '
            'export SANDBOX_BUILD_DIR="$OTHER_BUILD" && '
            'source ./sandbox_activate.sh >/dev/null && env',
            OTHER_BUILD=str(other), SINGULARITY_CACHEDIR=override,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"APPTAINER_CACHEDIR={other}/apptainer/cache", result.stdout)
        self.assertIn(f"SINGULARITY_CACHEDIR={override}", result.stdout)
        path = next(line[5:] for line in result.stdout.splitlines() if line.startswith("PATH="))
        self.assertNotIn(str(self.build / "venv/container/bin"), path.split(":"))
        self.assertIn(str(other / "venv/container/bin"), path.split(":"))

    def test_singularity_only_host_is_supported(self):
        (self.tools / "apptainer").rename(self.tools / "singularity")
        self.install()

    def test_missing_runtime_stops_before_installing_packages(self):
        (self.tools / "apptainer").unlink()
        result = self.shell("./bootstrap.sh --container")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Load your site's Apptainer or SingularityCE module", result.stdout)
        self.assertFalse(self.calls.exists())

    def test_unsupported_architecture_stops_before_installing_packages(self):
        result = self.shell("./bootstrap.sh --container", TEST_ARCH="aarch64")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Linux x86-64", result.stdout)
        self.assertFalse(self.calls.exists())

    def test_failed_install_is_not_reported_as_ready(self):
        result = self.shell("./bootstrap.sh --container", TEST_INSTALL_FAIL="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("Container host tools are ready", result.stdout)

    def test_container_setup_is_not_part_of_all(self):
        result = self.shell("./bootstrap.sh --all --container")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
