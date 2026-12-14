# Contributing to JalSanket

Branch from v3 and submit one reviewable phase per pull request. State assumptions, evidence, failure modes, test counts and known limitations. Use fixtures in tests only. Never commit phone lists, keys, private field notes or unlicensed data. Keep live delivery off.

Use Python 3.11. Install requirements.txt and requirements-dev.txt in a virtual environment, then run python -m playwright install chromium. Use an empty JALSANKET_DB_PATH and disable provider flags. Run python -m pytest, python -m ml.generate_reports --check and the static checks in .github/workflows/ci.yml.

Use semantic versions. Increment major for incompatible schema or API changes, minor for backward-compatible features and patch for fixes. Before tagging, have a second maintainer review migrations, a restore drill, data provenance, claims and rollback notes. Tag the reviewed commit and publish release notes including limitations. A tag never authorizes public delivery.
