# Contributing

Start with a small offline experiment. Describe the expected outcome, actual result and the simulated home whose decision is affected. Use invented inputs and include a command another person can repeat.

1. Keep changes focused. Explain any change to the local decision rule, household consent or offline behavior.
2. Add a regression test for unexpected behavior. Run `python3 -m unittest discover -s tests -v` with Python 3.10+ and check `git diff --check`.
3. Update the worked example and figure when the reference results change. Distinguish model output from physical measurements.
4. Review the diff for private information before sharing. Never include household measurements, credentials, real site diagrams or device identifiers.

Use [private vulnerability reporting](SECURITY.md) for sensitive findings. Follow the [Code of Conduct](CODE_OF_CONDUCT.md). Submit only material you have the right to contribute under [Apache 2.0](LICENSE).
