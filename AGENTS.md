# NovaTeX development

- Read README.md, docs/roadmap.zh-CN.md and docs/design.zh-CN.md. The current public test harness is in tools/bench.py. The initial task is listed in docs/development.md.
- Keep the default path compatible with the pinned LuaHBTeX source. An optimized path needs a reversible switch, a reference comparison and an explicit fallback reason. Keep original input documents intact.
- Run `python3 -m unittest discover -s tests -v` and `python3 tools/bench.py --case all --candidate lualatex`. Report any skips or missing dependencies. A self-comparison checks repeatability and supplies no speedup claim.
- Put generated assets and reports under out/. Only use public, redistributable test fixtures. Keep user documents, credentials and machine-specific paths out of commits.
- No running service or secret is needed. The disposable Linux provisioning procedure is in docs/development.md.
