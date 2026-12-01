# FastAPI skill (vendored)

Source: copied from fastapi 0.165.0

This is FastAPI's official agent skill, copied from the fastapi wheel
(`fastapi/.agents/skills/fastapi/` in site-packages). `LICENSE` is the
wheel's license file (MIT).

One change from the wheel: the FastAPI Cloud parts are removed, because the
portal doesn't deploy to FastAPI Cloud. That is `references/fastapi-cloud.md`,
plus the Deployment line in the Quick Reference and the "Deploy to FastAPI
Cloud" section in `SKILL.md`. Everything else is unchanged.

The copy comes from the wheel because the skill on FastAPI's master branch
describes features newer than the version we run. An agent that follows the
master copy can write code that doesn't work here. This copy matches the
fastapi in `uv.lock`.

## Refreshing it after a FastAPI bump

CI (the `lint` job) fails when the version in the Source line above doesn't
match fastapi's version in `uv.lock`. After a FastAPI bump, copy the skill
from the new wheel:

```sh
uv sync
src=$(uv run python -c 'import fastapi, pathlib; print(pathlib.Path(fastapi.__file__).parent / ".agents/skills/fastapi")')
lic=$(uv run python -c 'import importlib.metadata as m; print(next(f.locate() for f in m.files("fastapi") if f.name == "LICENSE"))')
rm -r .agents/skills/fastapi/SKILL.md .agents/skills/fastapi/references
cp -r "$src"/. .agents/skills/fastapi/
cp "$lic" .agents/skills/fastapi/LICENSE
rm .agents/skills/fastapi/references/fastapi-cloud.md
```

Then remove the FastAPI Cloud parts from `SKILL.md` (see above), set the new
version in the Source line, and commit the copy together with the bump.
