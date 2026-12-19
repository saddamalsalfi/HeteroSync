# Contributing

1. Read the [development guide](docs/DEVELOPMENT.md) and open a focused branch. Keep module and folder names stable across releases.
2. For changes to mappings or connectors, identify the engine, version, direction, source evidence, data-loss risks and negative cases. Never authorize a new transport from a directory entry alone.
3. Include offline regression tests. Run the unit suite and the 25-case lab audit. For UI changes, check English, Arabic and right-to-left layout. Distinguish simulated observations from live measurements.
4. Review the staged diff. Exclude credentials, private profiles, host identities, raw reports and working databases. Include provenance and upstream notices when necessary.
5. Submit a pull request with a short reproduction, expected and actual behavior, compatibility effects and any recovery steps. Follow the [code of conduct](CODE_OF_CONDUCT.md).
