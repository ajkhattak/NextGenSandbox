"""./bootstrap.sh --all: prerequisite checks, the build steps in order, and how
it stops and continues. The build scripts, compilers, and tools are stand-ins,
so these tests build nothing."""

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest

REPO = Path(__file__).resolve().parents[1]

STEP_STUB = textwrap.dedent(
    """\
    echo "{name} $*" >> "$STUB_CALLS"
    if [ "${{FAIL_STEP:-}}" = "{name}" ]; then
        echo "{name}: something went wrong"
        {fail}
    fi
    """
)


def write_executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


class BootstrapAllTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = self.tmp / "repo"
        self.calls = self.tmp / "calls.txt"
        self._copy_repository()
        self.tools = self.tmp / "tools"
        self._write_tools()

    def _copy_repository(self):
        repo = self.repo
        (repo / "scripts").mkdir(parents=True)
        shutil.copytree(REPO / "scripts" / "bootstrap", repo / "scripts" / "bootstrap")
        (repo / "configs").mkdir()
        shutil.copy(REPO / "configs" / "sandbox_settings.example.sh", repo / "configs")
        for name in ("bootstrap.sh", "sandbox_activate.sh"):
            shutil.copy(REPO / name, repo / name)
        (repo / ".gitmodules").write_text(
            '[submodule "extern/ngen-cal"]\n\tpath = extern/ngen-cal\n\turl = https://example.org/ngen-cal\n'
        )
        (repo / "extern" / "ngen-cal").mkdir(parents=True)
        (repo / "extern" / "ngen-cal" / "README.md").write_text("source\n")

        bootstrap_dir = repo / "scripts" / "bootstrap"
        # Step 1 is sourced by bootstrap.sh; it makes a pixi-style environment
        # that sandbox_activate.sh can activate.
        (bootstrap_dir / "build_sandbox.sh").write_text(
            STEP_STUB.format(name="sandbox", fail="return 1")
            + textwrap.dedent(
                """\
                mkdir -p "$SANDBOX_ENV/bin" "$SANDBOX_ENV/conda-meta"
                printf '#!/bin/sh\\n' > "$SANDBOX_ENV/bin/python"
                chmod +x "$SANDBOX_ENV/bin/python"
                touch "$SANDBOX_ENV/conda-meta/pixi"
                """
            )
        )
        write_executable(
            bootstrap_dir / "build_venv_subset.sh",
            "#!/usr/bin/env bash\n" + STEP_STUB.format(name="subset", fail="exit 1"),
        )
        write_executable(
            bootstrap_dir / "build_models.sh",
            "#!/usr/bin/env bash\n"
            'if [ "${STATUS:-}" = ON ]; then exit 0; fi\n'
            'echo "active=${CONDA_PREFIX:-}" >> "$STUB_CALLS"\n'
            'for arg in "$@"; do case "$arg" in NGEN=ON) name=ngen ;; MODELS=ON) name=models ;; TROUTE=ON) name=troute ;; esac; done\n'
            + STEP_STUB.format(name="$name", fail="exit 1").replace("{name}", "$name"),
        )

    def _write_tools(self):
        tools = self.tools
        # MPI compiler wrappers: real gcc for C, stand-ins for C++ and Fortran
        # that fail when asked to.
        for wrapper, backend, test_flag in (
            ("mpicc", "gcc", "FAIL_CC"),
            ("mpicxx", "g++", "FAIL_CXX"),
            ("mpifort", "gfortran", "FAIL_FC"),
        ):
            write_executable(
                tools / wrapper,
                textwrap.dedent(
                    f"""\
                    #!/bin/sh
                    case "$1" in
                      --showme:command) echo {backend}; exit 0 ;;
                      --version) echo "{backend} (stand-in) 13.2.0"; exit 0 ;;
                    esac
                    if [ -n "${{{test_flag}:-}}" ]; then
                      echo "{wrapper}: error: cannot compile" >&2
                      exit 1
                    fi
                    if [ -n "${{FAIL_NETCDF_MODULE:-}}" ]; then
                      case "$*" in *netcdf*) echo "Fatal Error: Cannot read module file 'netcdf.mod'" >&2; exit 1 ;; esac
                    fi
                    out=""
                    while [ $# -gt 0 ]; do
                      if [ "$1" = "-o" ]; then out="$2"; fi
                      shift
                    done
                    [ -n "$out" ] && : > "$out"
                    exit 0
                    """
                ),
            )
        write_executable(
            tools / "cmake",
            textwrap.dedent(
                """\
                #!/bin/sh
                if [ "$1" = "--version" ]; then echo "cmake version ${FAKE_CMAKE_VERSION:-3.28.3}"; exit 0; fi
                for name in MPI Boost SQLite3 UDUNITS2 NetCDF; do
                  case " ${MISSING_LIBRARIES:-} " in
                    *" $name "*) echo "-- SANDBOX_PREREQ|$name|MISSING|$name was not found" ;;
                    *) echo "-- SANDBOX_PREREQ|$name|OK|$name found" ;;
                  esac
                done
                """
            ),
        )
        write_executable(
            tools / "nf-config",
            textwrap.dedent(
                f"""\
                #!/bin/sh
                case "$1" in
                  --version) echo "netCDF-Fortran 4.6.1" ;;
                  --fflags) echo "-I{self.tmp}/netcdf/include" ;;
                  --prefix) echo "{self.tmp}/netcdf" ;;
                esac
                """
            ),
        )
        (self.tmp / "netcdf" / "include").mkdir(parents=True)
        write_executable(tools / "pixi", "#!/bin/sh\necho 'pixi 0.87.0'\n")
        # The same checks on every computer that runs the tests: Linux on x86_64.
        # FAKE_OS=Darwin checks the macOS prerequisites.
        write_executable(
            tools / "uname",
            '#!/bin/sh\ncase "$1" in -m) echo "${FAKE_ARCH:-x86_64}" ;; *) echo "${FAKE_OS:-Linux}" ;; esac\n',
        )
        # The macOS version, read on macOS only, so a Linux computer can check
        # the macOS prerequisites too.
        write_executable(tools / "sw_vers", "#!/bin/sh\necho 15.0\n")
        write_executable(tools / "curl", '#!/bin/sh\n[ -z "${OFFLINE:-}" ]\n')

    def run_all(self, *args, activate=True, **extra_env):
        env = {
            "PATH": f"{self.tools}:/usr/bin:/bin",
            "HOME": str(self.tmp),
            "TMPDIR": str(self.tmp),
            "STUB_CALLS": str(self.calls),
            "NO_COLOR": "1",
            **extra_env,
        }
        command = "./bootstrap.sh --all " + " ".join(args)
        if activate:
            command = "source ./sandbox_activate.sh >/dev/null && " + command
        return subprocess.run(
            ["bash", "-c", command], cwd=self.repo, env=env, capture_output=True, text=True
        )

    def step_calls(self):
        if not self.calls.exists():
            return []
        return [line.split()[0] for line in self.calls.read_text().splitlines() if not line.startswith("active=")]

    def test_builds_every_step_in_order_with_the_new_environment_active(self):
        result = self.run_all()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("All build prerequisites were found.", output)
        for line in (
            "[OK]      MPI compiler wrappers:",
            "[OK]      C compiler: CC=",
            "[OK]      C++17 compiler: CXX=",
            "[OK]      Fortran compiler: FC=",
            "[OK]      CMake 3.28.3",
            "[OK]      Boost found",
            "[OK]      The Fortran compiler reads NetCDF-Fortran's netcdf module",
            "[1/5] Python environments (./bootstrap.sh --sandbox)",
            "[5/5] t-route (./bootstrap.sh --troute)",
            "All 5 steps finished",
            "Setup is complete. Next:",
            "source ./sandbox_activate.sh",
            "sandbox --conf --run -i examples/tutorial/1_offline/sandbox_config.yaml",
            "sandbox download all",
            "docs/tutorial_online.md",
        ):
            self.assertIn(line, output)
        # The offline tutorial comes first, then the download.
        self.assertNotIn("sandbox_test.py", output)
        self.assertEqual(self.step_calls(), ["sandbox", "subset", "ngen", "models", "troute"])
        # Steps 3-5 run with the environment from step 1 active.
        active = [line for line in self.calls.read_text().splitlines() if line.startswith("active=")]
        env_dir = str(self.repo / "build" / "venv" / "sandbox")
        self.assertEqual(active, [f"active={env_dir}"] * 3)
        logs = sorted(p.name for p in (self.repo / "build" / "logs").iterdir())
        self.assertEqual(
            logs,
            [
                "bootstrap_all_1_sandbox.log",
                "bootstrap_all_2_subset.log",
                "bootstrap_all_3_ngen.log",
                "bootstrap_all_4_models.log",
                "bootstrap_all_5_troute.log",
            ],
        )

    def test_missing_prerequisites_stop_before_anything_is_built(self):
        result = self.run_all(FAIL_FC="1", MISSING_LIBRARIES="Boost UDUNITS2")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("[PROBLEM] Fortran compiler FC=", output)
        self.assertIn("mpifort: error: cannot compile", output)
        self.assertIn("Boost was not found", output)
        self.assertIn("UDUNITS2 was not found", output)
        self.assertIn("3 problems to fix:", output)
        self.assertIn("Boost 1.86 or newer", output)
        self.assertIn("set BOOST_ROOT", output)
        self.assertIn("Nothing was built.", output)
        self.assertEqual(self.step_calls(), [])

    def test_each_problem_has_a_hint(self):
        result = self.run_all(FAIL_CXX="1", OFFLINE="1", FAKE_CMAKE_VERSION="3.10.2")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("No internet access to: github.com conda.anaconda.org pypi.org", output)
        self.assertIn("C++17 compiler CXX=", output)
        self.assertIn("ngen needs a C++ compiler with C++17 support", output)
        self.assertIn("CMake 3.10.2 is older than 3.17", output)
        self.assertIn("3 problems to fix:", output)
        self.assertEqual(self.step_calls(), [])

    def test_fortran_compiler_must_read_the_netcdf_module(self):
        result = self.run_all(FAIL_NETCDF_MODULE="1")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("cannot use NetCDF-Fortran's netcdf module", output)
        self.assertIn("Cannot read module file 'netcdf.mod'", output)
        self.assertIn("built with the same Fortran compiler", output)

    def test_requires_the_sandbox_environment_loaded(self):
        result = self.run_all(activate=False)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("The Sandbox environment is not loaded in this shell", output)
        self.assertIn("Run: source ./sandbox_activate.sh", output)
        self.assertNotIn("Compilers", output)
        self.assertEqual(self.step_calls(), [])

    def test_missing_submodules_and_mpi_are_reported(self):
        shutil.rmtree(self.repo / "extern" / "ngen-cal")
        (self.repo / "extern" / "ngen-cal").mkdir()
        for wrapper in ("mpicc", "mpicxx", "mpifort"):
            (self.tools / wrapper).unlink()
        result = self.run_all()
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("Submodules are not downloaded: extern/ngen-cal", output)
        self.assertIn("git submodule update --init --recursive", output)
        self.assertIn("MPI compiler wrappers not found: mpicc mpicxx mpifort", output)
        self.assertIn("C compiler: CC is not set", output)
        self.assertIn("ngen's libraries are checked once the C and C++ compilers work", output)

    def test_stops_at_a_failed_step_and_continues_from_it(self):
        result = self.run_all(FAIL_STEP="ngen")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("ngen: something went wrong", output)
        self.assertIn("Step 3 of 5 did not finish: ngen (./bootstrap.sh --ngen)", output)
        self.assertIn("bootstrap_all_3_ngen.log", output)
        self.assertIn("SANDBOX_BUILD_JOBS=1", output)
        self.assertIn("Steps 1-2 are checked again and skipped where they are up to date", output)
        self.assertIn("./bootstrap.sh --ngen", output)
        self.assertEqual(self.step_calls(), ["sandbox", "subset", "ngen"])
        self.assertIn("ngen: something went wrong", (self.repo / "build" / "logs" / "bootstrap_all_3_ngen.log").read_text())

        # After the fix, --all runs again; the real build scripts skip what is up to date.
        self.calls.unlink()
        result = self.run_all()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.step_calls(), ["sandbox", "subset", "ngen", "models", "troute"])

    def test_failed_first_step_stops_before_the_others(self):
        result = self.run_all(FAIL_STEP="sandbox")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("Step 1 of 5 did not finish: Python environments", output)
        self.assertIn("pixi Cannot Download Packages", output)
        self.assertEqual(self.step_calls(), ["sandbox"])

    def test_rerun_hint_drops_clean(self):
        result = self.run_all("--clean", FAIL_STEP="models")
        output = result.stdout + result.stderr
        self.assertIn("run ./bootstrap.sh --all again without --clean", output)
        self.assertIn("CLEAN=true", self.calls.read_text())

    def test_all_is_used_alone(self):
        result = self.run_all("--ngen")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertIn("--all builds every component in order", output)
        self.assertEqual(self.step_calls(), [])

    def test_skip_leaves_out_a_step(self):
        result = self.run_all("--skip", "subset")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("[2/5] Subsetting environment (./bootstrap.sh --subset)", output)
        self.assertIn("Skipped (--skip subset).", output)
        self.assertIn("All 5 steps finished, except the skipped ones: subset", output)
        self.assertIn("Skipped with --skip: subset. To build them later:\n  ./bootstrap.sh --subset", output)
        self.assertEqual(self.step_calls(), ["sandbox", "ngen", "models", "troute"])
        logs = sorted(p.name for p in (self.repo / "build" / "logs").iterdir())
        self.assertNotIn("bootstrap_all_2_subset.log", logs)

    def test_skip_takes_a_list_or_repeats(self):
        for args in (("--skip=subset,troute",), ("--skip", "subset", "--skip", "troute")):
            with self.subTest(args=args):
                if self.calls.exists():
                    self.calls.unlink()
                result = self.run_all(*args)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, output)
                self.assertEqual(self.step_calls(), ["sandbox", "ngen", "models"])
                self.assertIn("./bootstrap.sh --subset --troute", output)

    def test_skip_sandbox_uses_the_built_environment(self):
        result = self.run_all("--skip", "sandbox")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("--skip sandbox needs the Python environments built already", output)
        self.assertEqual(self.step_calls(), [])

        self.assertEqual(self.run_all().returncode, 0)
        self.calls.unlink()
        result = self.run_all("--skip", "sandbox")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.step_calls(), ["subset", "ngen", "models", "troute"])
        active = [
            os.path.realpath(line[len("active="):])
            for line in self.calls.read_text().splitlines()
            if line.startswith("active=")
        ]
        self.assertEqual(active, [os.path.realpath(self.repo / "build" / "venv" / "sandbox")] * 3)

    def test_rerun_hint_keeps_skip(self):
        result = self.run_all("--skip", "subset", FAIL_STEP="models")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("run ./bootstrap.sh --all --skip subset again", output)

    def test_skip_needs_a_known_step_and_all(self):
        for args, message in (
            (("--skip", "ngn"), "--skip ngn: unknown step"),
            (("--skip",), "--skip needs a step"),
        ):
            with self.subTest(args=args):
                result = self.run_all(*args)
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 1, output)
                self.assertIn(message, output)
        result = subprocess.run(
            ["bash", "./bootstrap.sh", "--ngen", "--skip", "subset"],
            cwd=self.repo, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("--skip works with --all only", result.stdout)
        self.assertEqual(self.step_calls(), [])

    def test_skipped_steps_are_not_checked_on_macos(self):
        # No Homebrew and no R: both are problems, unless their step is skipped.
        homebrew = "Homebrew not found"
        r = "Rscript not found; on macOS, subsetting uses your own R"
        result = self.run_all(FAKE_OS="Darwin", FAKE_ARCH="arm64")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn(homebrew, output)
        self.assertIn(r, output)
        result = self.run_all("--skip", "subset", FAKE_OS="Darwin", FAKE_ARCH="arm64")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn(homebrew, output)
        self.assertNotIn(r, output)
        result = self.run_all("--skip", "subset,troute", FAKE_OS="Darwin", FAKE_ARCH="arm64")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertNotIn(homebrew, output)
        self.assertNotIn(r, output)
        self.assertNotIn("\nmacOS\n", output)

    def test_help_shows_the_one_command_install(self):
        usage = subprocess.run(
            ["bash", str(REPO / "bootstrap.sh"), "--help"], capture_output=True, text=True
        ).stdout
        self.assertIn("First-time install with one command:", usage)
        self.assertIn("  ./bootstrap.sh --all\n", usage)
        self.assertIn("The same, one step at a time:", usage)
        self.assertIn("--all       Check the compilers, libraries, and tools", usage)
        self.assertIn("--skip STEP With --all: leave out one step", usage)


class ActivateEnvironmentOnlyTest(unittest.TestCase):
    def test_env_only_activation_keeps_the_loaded_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "scripts" / "bootstrap").mkdir(parents=True)
            shutil.copy(REPO / "scripts" / "bootstrap" / "sandbox_env.sh", repo / "scripts" / "bootstrap")
            shutil.copy(REPO / "sandbox_activate.sh", repo)
            (repo / "sandbox_settings.sh").write_text('echo "settings were read"\nexport CC=from-settings\n')
            env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "CC": "chosen-earlier"}
            script = 'SANDBOX_ACTIVATE_ENV_ONLY=1; export SANDBOX_ACTIVATE_ENV_ONLY; source ./sandbox_activate.sh; echo "CC=$CC"'
            result = subprocess.run(["bash", "-c", script], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("settings were read", result.stdout)
            self.assertIn("CC=chosen-earlier", result.stdout)
            result = subprocess.run(
                ["bash", "-c", 'source ./sandbox_activate.sh; echo "CC=$CC"'],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertIn("settings were read", result.stdout)
            self.assertIn("CC=from-settings", result.stdout)


class LibraryCheckTest(unittest.TestCase):
    """The CMake project that looks for ngen's libraries, run with the real CMake."""

    def test_reports_each_library(self):
        cmake = shutil.which("cmake")
        if cmake is None or shutil.which("cc") is None or shutil.which("c++") is None:
            self.skipTest("needs cmake and C and C++ compilers")
        with tempfile.TemporaryDirectory() as tmp:
            boost = Path(tmp) / "boost" / "include" / "boost"
            boost.mkdir(parents=True)
            (boost / "config.hpp").write_text("")
            (boost / "version.hpp").write_text('#define BOOST_VERSION 107400\n#define BOOST_LIB_VERSION "1_74"\n')
            env = {**os.environ, "BOOST_ROOT": str(Path(tmp) / "boost")}
            env.pop("NETCDF_ROOT", None)
            result = subprocess.run(
                [cmake, "-S", str(REPO / "scripts" / "bootstrap" / "prerequisites"), "-B", str(Path(tmp) / "build")],
                env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            lines = [line[3:] for line in result.stdout.splitlines() if line.startswith("-- SANDBOX_PREREQ|")]
            self.assertEqual([line.split("|")[1] for line in lines], ["MPI", "Boost", "SQLite3", "UDUNITS2", "NetCDF"])
            for line in lines:
                self.assertIn(line.split("|")[2], ("OK", "MISSING"))
            boost_line = next(line for line in lines if line.split("|")[1] == "Boost")
            self.assertIn("Boost 1.74.0 was found", boost_line)
            self.assertIn("ngen needs 1.86 or newer", boost_line)


class BuildModelsExitStatusTest(unittest.TestCase):
    def test_a_failed_ngen_build_is_an_error(self):
        script = REPO / "scripts" / "bootstrap" / "build_models.sh"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            build = tmp / "build"
            env_dir = build / "venv" / "sandbox"
            write_executable(env_dir / "bin" / "python", "#!/bin/sh\nexit 1\n")
            # git cannot clone ngen here.
            write_executable(tmp / "tools" / "git", '#!/bin/sh\necho "fatal: unable to access" >&2\nexit 128\n')
            env = {
                "PATH": f"{tmp / 'tools'}:/usr/bin:/bin", "HOME": str(tmp),
                "SANDBOX_DIR": str(REPO), "SANDBOX_BUILD_DIR": str(build),
                "NGEN_DIR": str(build / "ngen"), "SANDBOX_ENV": str(env_dir),
                "CONDA_PREFIX": str(env_dir),
            }
            result = subprocess.run(["bash", str(script), "NGEN=ON"], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("ngen did not build", result.stderr)


if __name__ == "__main__":
    unittest.main()
