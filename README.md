# Fernweave Build Tool (`fernweave-build`)

A manifest-driven build tool written entirely in Fernweave. It parses a
line-oriented manifest, expands target groups, creates output directories, and
invokes the self-hosting compiler (`fweavec`) to produce canonical
`fernweave-ir/1` files. The launcher is `./fweave-build`.

## Usage

```
fweave-build [-f|--file MANIFEST] [--list] [TARGET ...]
```

- With no targets, builds the manifest's `default` targets (or every target in
  manifest order if no `default` line exists).
- Named targets may be `target` or `group` names; groups expand transitively
  and duplicates are built once in manifest order.
- `--list` prints the resolved manifest summary and exits without building.
- `-f PATH` / `--file PATH` / `--file=PATH` selects a manifest (default:
  `fernweave.build` in the current directory).
- Output lines during a build are `built <name> -> <display-path>`.
- Errors go to stderr as `fweave-build: error: ...` and exit with status 1.
  Compiler failures include the compiler's stderr/stdout and stop subsequent
  targets from building.

## Manifest format

The default manifest name is `fernweave.build`. It is a UTF-8 text file with
one directive per line; `#` starts a comment that runs to end of line; blank
lines are ignored; fields are separated by whitespace (paths cannot contain
spaces).

```
# example
outdir dist
compiler subprojects/compiler/fweavec
default app
target app src/app.fweave
target lib src/lib.fweave lib.kwbc
target tool src/tool.fweave tools/tool.kwbc
group all app lib
group everything all tool
```

Directives:

| Directive | Meaning |
| --- | --- |
| `outdir PATH` | Output directory, resolved relative to the manifest's directory. Default: `build`. |
| `compiler PATH` | Compiler path, resolved relative to the manifest's directory. Optional. |
| `default NAME...` | Targets/groups built with no command-line targets. May appear multiple times; names concatenate. |
| `target NAME SRC [OUT]` | Compile `SRC` to `OUTDIR/OUT`. `OUT` defaults to `NAME.kwbc`. `SRC` and `OUT` are resolved relative to the manifest's directory (absolute paths are kept). |
| `group NAME DEP...` | Aggregate target/group name. Groups may reference other groups. |

Validation: duplicate target/group names, missing directive arguments, unknown
directives, unknown targets (including typos inside a group), missing source
files, and empty manifests are all reported as errors with line numbers where
applicable.

## Compiler discovery

The compiler is chosen in this order:

1. `compiler PATH` directive in the manifest (resolved relative to the
   manifest directory);
2. `FWEAVE_COMPILER` environment variable (an absolute/relative path, or a
   bare command name looked up on `PATH`);
3. `subprojects/compiler/fweavec` relative to the current directory (the
   normal case when running from the repository root);
4. `../compiler/fweavec` relative to the manifest directory.

If the selected compiler path contains `/` and does not exist, the build fails
with `compiler not found`. Otherwise the tool invokes:

```
<compiler> compile <absolute-source-path> -o <absolute-output-path>
```

After a successful compile, outputs are canonical JSON IR and can be executed
with `./fweave run <output.kwbc>`.

## `--list` output

```
outdir: dist
compiler: /path/to/subprojects/compiler/fweavec
default: app
targets:
  app: src/app.fweave -> dist/app.kwbc
  lib: src/lib.fweave -> dist/lib.kwbc
groups:
  all: app lib
```

`default:` shows the effective defaults (all target names if no `default`
line); `compiler: (none)` is shown if discovery found nothing.

## Implementation notes

`src/build.fweave` is expression-only, branchless, and loopless under the
language rules:

- manifest lines are parsed with a `fold` over `enumerate(lines(text))`
  carrying a parser state record (first error wins);
- CLI flags are parsed with a `fold` over the argument list;
- group expansion is a bounded `fold` fixed point (at most `len(groups) + 1`
  passes, so cycles are safe);
- targets are selected with `filter`/`contains` and built with a `fold` that
  stops at the first failure;
- invoking the compiler and creating directories use the host builtins `run`
  and `make_dir`, both returning `Result` records.

## Layout

```
fweave-build                     executable launcher
src/build.fweave                 manifest parser, target expansion, CLI
tests/test_build.py              18 tests: list, groups, real compiler,
                                 relative paths, fake compiler argv, failures,
                                 parse errors, CLI errors, compiler discovery
README.md
```

## Testing

Run from the repository root after `./fweave check subprojects/build/src/build.fweave`:

```
python3 -m unittest discover -s subprojects/build/tests -v
```

The tests create temporary projects, run the real self-hosting compiler and
execute the resulting IR, and also use fake compiler scripts to verify exact
argv forwarding and failure propagation.

## Limits

- Manifest paths may not contain spaces.
- No incremental rebuild timestamps: every selected target is recompiled.
- No parallel builds, custom commands, variables, or environment interpolation
  beyond `outdir`, `compiler`, `default`, `target`, and `group`.
- The tool changes no process working directory; all paths are resolved to
  absolute paths before invoking the compiler.
