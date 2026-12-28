# Contributing

Bug reports, ideas and pull requests are welcome.

## Ask a question

Ask in [Discussions](https://github.com/twwn/yomyomi/discussions), not in an issue.

## Report a bug

Use the [bug form](https://github.com/twwn/yomyomi/issues/new/choose).
[Troubleshooting](docs/troubleshooting.md#logs) says where the logs are.

## Set up

[Development](docs/development.md) has the steps, and says how the parts fit together.

## Check

The [checks](docs/development.md#checks) have to pass, as they do on GitHub.
If a change touches what uses the models, the [self-test](docs/development.md#with-the-models) has to pass too.

## Change

- One change per pull request. A fix or a new feature comes with a test that fails without it, or an [example](docs/development.md#examples) if it needs the models.
- Docs under `docs/` follow the change, and so do the [man pages](docs/development.md#the-man-pages).
- Commit subjects start with a type (`fix:`, `feat:`, `perf:`, `refactor:`, `test:`, `docs:`, `build:`, `chore:`) and say what was wrong.
- Write briefly: one fact per line.

Especially welcome:

- Another language, such as Chinese or Arabic. [Another language](docs/development.md#another-language) says what one needs. Open an issue first.
- A Hebrew or Japanese sentence that is analysed wrongly, with what is right.
- Reports from other hardware: AMD cards, smaller NVIDIA cards, other distributions and compositors.
