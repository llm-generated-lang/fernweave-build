"""Tests for the Fernweave build tool (fweave-build)."""

import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SUB = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(SUB))
BUILD = os.path.join(SUB, "fweave-build")
FWEAVE = os.path.join(ROOT, "fweave")
COMPILER = os.path.join(ROOT, "subprojects", "compiler", "fweavec")


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fweave-build-")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def write(self, name, text, executable=False):
        p = self.path(name)
        parent = os.path.dirname(p)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        if executable:
            os.chmod(p, 0o755)
        return p

    def run_build(self, args, env=None, cwd=ROOT, timeout=120):
        e = dict(os.environ)
        if env:
            e.update(env)
        return subprocess.run([BUILD, *args], capture_output=True, text=True,
                              cwd=cwd, env=e, timeout=timeout)

    def manifest(self, lines, name="fernweave.build"):
        return self.write(name, "\n".join(lines) + "\n")

    def make_project(self):
        self.write("src/hello.fweave", 'fn main(args) = print("hello from app")\n')
        self.write("src/lib.fweave", "fn twice(x) = x * 2\n")
        self.write("src/tool.fweave", 'fn main(args) = print("tool ok")\n')
        return self.manifest([
            "# demo project",
            "outdir dist",
            "default app",
            "target app src/hello.fweave",
            "target lib src/lib.fweave lib.kwbc",
            "target tool src/tool.fweave tools/tool.kwbc",
            "group all app lib",
            "group nested all tool",
        ])

    def test_list_output(self):
        m = self.make_project()
        r = self.run_build(["-f", m, "--list"])
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout
        self.assertIn("outdir: dist", out)
        self.assertIn("compiler: " + COMPILER, out)
        self.assertIn("default: app", out)
        self.assertIn("targets:", out)
        self.assertIn("  app: src/hello.fweave -> dist/app.kwbc", out)
        self.assertIn("  lib: src/lib.fweave -> dist/lib.kwbc", out)
        self.assertIn("  tool: src/tool.fweave -> dist/tools/tool.kwbc", out)
        self.assertIn("groups:", out)
        self.assertIn("  all: app lib", out)
        self.assertIn("  nested: all tool", out)

    def test_build_default_target_with_real_compiler(self):
        m = self.make_project()
        r = self.run_build(["-f", m])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("built app -> dist/app.kwbc", r.stdout)
        self.assertNotIn("built lib", r.stdout)
        out = self.path("dist", "app.kwbc")
        self.assertTrue(os.path.exists(out))
        self.assertFalse(os.path.exists(self.path("dist", "lib.kwbc")))
        run = subprocess.run([FWEAVE, "run", out], capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "hello from app\n")

    def test_build_named_targets_group_and_custom_outputs(self):
        m = self.make_project()
        # --file= form; group "all" expands to app and lib.
        r = self.run_build(["--file=" + m, "all"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "built app -> dist/app.kwbc",
            "built lib -> dist/lib.kwbc",
        ])
        self.assertTrue(os.path.exists(self.path("dist", "app.kwbc")))
        self.assertTrue(os.path.exists(self.path("dist", "lib.kwbc")))
        self.assertFalse(os.path.exists(self.path("dist", "tools", "tool.kwbc")))
        # Nested group expands and creates nested output directories.
        r = self.run_build(["-f", m, "nested"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "built app -> dist/app.kwbc",
            "built lib -> dist/lib.kwbc",
            "built tool -> dist/tools/tool.kwbc",
        ])
        run = subprocess.run([FWEAVE, "run", self.path("dist", "tools", "tool.kwbc")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "tool ok\n")

    def test_build_single_target_by_name(self):
        m = self.make_project()
        r = self.run_build(["-f", m, "lib"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "built lib -> dist/lib.kwbc")
        self.assertFalse(os.path.exists(self.path("dist", "app.kwbc")))

    def test_defaults_fall_back_to_all_targets_in_manifest_order(self):
        self.write("src/a.fweave", "fn main(args) = print(\"a\")\n")
        self.write("src/b.fweave", "fn main(args) = print(\"b\")\n")
        m = self.manifest([
            "outdir out",
            "target a src/a.fweave",
            "target b src/b.fweave",
        ])
        r = self.run_build(["-f", m])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "built a -> out/a.kwbc", "built b -> out/b.kwbc"])

    def test_multiple_defaults_and_deduplication(self):
        m = self.make_project()
        m2 = self.manifest([
            "outdir dist",
            "default app all app",
            "target app src/hello.fweave",
            "target lib src/lib.fweave",
            "group all app lib",
        ], name="dedupe.build")
        r = self.run_build(["-f", m2])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "built app -> dist/app.kwbc", "built lib -> dist/lib.kwbc"])

    def test_relative_outdir_and_source_resolution_relative_to_manifest(self):
        m = self.write("proj/fernweave.build", "\n".join([
            "outdir ../out",
            "target x hello.fweave",
        ]) + "\n")
        self.write("proj/hello.fweave", 'fn main(args) = print("nested")\n')
        r = self.run_build(["-f", m, "x"])
        self.assertEqual(r.returncode, 0, r.stderr)
        out = self.path("out", "x.kwbc")
        self.assertTrue(os.path.exists(out), r.stdout + r.stderr)
        run = subprocess.run([FWEAVE, "run", out], capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(run.stdout, "nested\n")

    def test_compiler_directive_and_env_override(self):
        log = self.path("fake.log")
        fake = self.write("fake-compiler", (
            "#!/bin/sh\n"
            "printf '%s\\n' \"$@\" > \"" + log + "\"\n"
            "out=\"\"\n"
            "while [ $# -gt 0 ]; do\n"
            "  if [ \"$1\" = \"-o\" ]; then out=\"$2\"; shift 2; else shift; fi\n"
            "done\n"
            "mkdir -p \"$(dirname \"$out\")\"\n"
            "echo fake > \"$out\"\n"
            "exit 0\n"), executable=True)
        # The manifest sits in a subdirectory; compiler path is resolved
        # relative to the manifest directory.
        rel = os.path.relpath(fake, self.path("proj"))
        self.write("proj/src/x.fweave", 'fn main(args) = print("x")\n')
        m = self.write("proj/fernweave.build", "\n".join([
            "outdir build",
            "compiler " + rel,
            "target x src/x.fweave",
        ]) + "\n")
        r = self.run_build(["-f", m])
        self.assertEqual(r.returncode, 0, r.stderr)
        out = self.path("proj", "build", "x.kwbc")
        self.assertTrue(os.path.exists(out))
        with open(out) as f:
            self.assertEqual(f.read().strip(), "fake")
        with open(log) as f:
            args = f.read().splitlines()
        self.assertEqual(args, ["compile", self.path("proj", "src", "x.fweave"),
                                "-o", out])
        # The list output reflects the directive.
        r = self.run_build(["-f", m, "--list"])
        self.assertIn("compiler: " + fake, r.stdout)

    def test_env_compiler_override(self):
        log = self.path("env.log")
        fake = self.write("env-compiler", (
            "#!/bin/sh\n"
            "echo \"$@\" > \"" + log + "\"\n"
            "exit 0\n"), executable=True)
        self.write("src/a.fweave", "fn main(args) = 1\n")
        m = self.manifest(["outdir d", "target a src/a.fweave"])
        r = self.run_build(["-f", m], env={"FWEAVE_COMPILER": fake})
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(log) as f:
            self.assertIn("compile", f.read())

    def test_compiler_failure_propagates_and_stops(self):
        bad = self.write("bad-compiler", (
            "#!/bin/sh\n"
            "echo 'boom: compile exploded' >&2\n"
            "exit 3\n"), executable=True)
        self.write("src/a.fweave", "fn main(args) = 1\n")
        self.write("src/b.fweave", "fn main(args) = 2\n")
        m = self.manifest([
            "outdir d",
            "compiler " + bad,
            "target a src/a.fweave",
            "target b src/b.fweave",
        ])
        r = self.run_build(["-f", m])
        self.assertEqual(r.returncode, 1)
        self.assertIn("compiler failed for target a (status 3)", r.stderr)
        self.assertIn("boom: compile exploded", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_real_compiler_syntax_error_is_reported(self):
        self.write("src/broken.fweave", "fn main(args) =\n  if true then 1 else 2\n")
        m = self.manifest(["outdir d", "target broken src/broken.fweave"])
        r = self.run_build(["-f", m])
        self.assertEqual(r.returncode, 1)
        self.assertIn("compiler failed for target broken", r.stderr)
        self.assertIn("branching is forbidden", r.stderr)
        self.assertFalse(os.path.exists(self.path("d", "broken.kwbc")))

    def test_missing_source_error(self):
        m = self.manifest(["outdir d", "target nope src/missing.fweave"])
        r = self.run_build(["-f", m])
        self.assertEqual(r.returncode, 1)
        self.assertIn("source file not found for target nope", r.stderr)

    def test_unknown_target_and_bad_group_dep(self):
        self.write("src/a.fweave", "fn main(args) = 1\n")
        m = self.manifest([
            "outdir d",
            "target a src/a.fweave",
            "group g a b",
        ])
        r = self.run_build(["-f", m, "nope"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown target: nope", r.stderr)
        r = self.run_build(["-f", m, "g"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown target: b", r.stderr)

    def test_empty_manifest_has_nothing_to_build(self):
        m = self.manifest(["# only comments", "", "outdir x"])
        r = self.run_build(["-f", m])
        self.assertEqual(r.returncode, 1)
        self.assertIn("no targets to build", r.stderr)
        r = self.run_build(["-f", m, "--list"])
        self.assertEqual(r.returncode, 0)
        self.assertIn("default: ", r.stdout)

    def test_manifest_parse_errors(self):
        cases = [
            (["outdir"], "outdir expects exactly one path"),
            (["compiler"], "compiler expects exactly one path"),
            (["default"], "default expects at least one target"),
            (["target a"], "target expects NAME SOURCE [OUTPUT]"),
            (["target a b c d"], "target expects NAME SOURCE [OUTPUT]"),
            (["group g"], "group expects NAME DEP..."),
            (["frobnicate x"], "unknown directive 'frobnicate'"),
        ]
        for i, (lines, needle) in enumerate(cases):
            m = self.manifest(lines, name=f"bad{i}.build")
            r = self.run_build(["-f", m])
            self.assertEqual(r.returncode, 1, lines)
            self.assertIn("manifest error:", r.stderr, lines)
            self.assertIn("line 1", r.stderr, lines)
            self.assertIn(needle, r.stderr, lines)

    def test_duplicate_names_rejected(self):
        self.write("src/a.fweave", "fn main(args) = 1\n")
        for lines in [
            ["target a src/a.fweave", "target a src/a.fweave"],
            ["target a src/a.fweave", "group a a"],
            ["group g a", "target g src/a.fweave"],
        ]:
            m = self.manifest(lines, name="dup.build")
            r = self.run_build(["-f", m, "--list"])
            self.assertEqual(r.returncode, 1, lines)
            self.assertIn("manifest error:", r.stderr)
            self.assertIn("duplicate target or group 'a'" if any("a" in l.split()[1:2] for l in lines)
                          else "duplicate target or group 'g'", r.stderr)

    def test_missing_manifest_and_cli_errors(self):
        missing = self.path("nope.build")
        r = self.run_build(["-f", missing])
        self.assertEqual(r.returncode, 1)
        self.assertIn("cannot read", r.stderr)
        r = self.run_build(["-f"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("option --file requires a path", r.stderr)
        r = self.run_build(["--bogus"])
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown option: --bogus", r.stderr)
        # Default manifest path is fernweave.build in the current directory.
        r = self.run_build(["--list"], cwd=self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("fernweave.build", r.stderr)

    def test_no_compiler_found(self):
        self.write("src/a.fweave", "fn main(args) = 1\n")
        m = self.manifest(["outdir d", "target a src/a.fweave"])
        r = self.run_build(["-f", m], env={"FWEAVE_COMPILER": ""}, cwd=self.dir)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no compiler found", r.stderr)


if __name__ == "__main__":
    unittest.main()
