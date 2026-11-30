# Installation and first use

## Try the local tools

Use Git, Python 3.12 and Pillow. From PowerShell, clone the repository and install the documented dependencies in a separate virtual environment.

```powershell
git clone https://github.com/brayan-carlo/tower-sprite-pipeline.git
Set-Location tower-sprite-pipeline
$venvDirectory = Join-Path $env:USERPROFILE '.venvs\tower-sprite-pipeline'
python -m venv $venvDirectory
$pythonExe = Join-Path $venvDirectory 'Scripts\python.exe'
& $pythonExe -m pip install -r requirements.txt
& $pythonExe -B examples/build.py --check
& $pythonExe -B scripts/generic_sprite_workflow.py plan --request "correr de manera salvaje hacia la derecha"
```

The check rebuilds four game previews, compares the 32 native poses with the reviewed PNGs and verifies timing. The planner prints a right-facing run of eight frames at 100 ms. For a different timing in the CLI, pass explicit numbers.

```powershell
& $pythonExe -B scripts/generic_sprite_workflow.py plan --request "run right" --frames 6 --frame-ms 80
& $pythonExe -B scripts/generic_sprite_workflow.py plan --request "camina de perfil, gira hacia mí y ataca" --source-orientation left
```

These commands run without FAL. The managed provider route additionally uses Node.js and the video route uses FFmpeg. The bundled runtime or `TOWER_SPRITE_FFMPEG_EXE` can supply FFmpeg. Runtime and platform coverage for this release is recorded in [VALIDATION.md](VALIDATION.md).

## Install the skill in Codex

For a new user-level installation, clone this repository directly into your user skills directory. Choose a separate path for experimenting if you already maintain an installed copy.

```powershell
$skillDirectory = Join-Path $env:USERPROFILE '.agents\skills\tower-sprite-pipeline'
if (Test-Path -LiteralPath $skillDirectory) {
    throw 'A skill with this name is already installed. Review it before updating.'
}
New-Item -ItemType Directory -Force -Path (Split-Path $skillDirectory) | Out-Null
git clone https://github.com/brayan-carlo/tower-sprite-pipeline.git $skillDirectory
```

Open Codex with the skill available, attach an isolated PNG and ask for one action and view. You can name `$tower-sprite-pipeline` explicitly. [Skill entry point](../SKILL.md)

## Use FAL for new motion

Set `FAL_KEY` in the account or process environment used by Codex. On Windows, use **Edit environment variables for your account**, then reopen the application to load the value. The workflow reads the process environment or the Windows user environment. Keep the key out of the repository, command arguments, issue bodies and chat messages.

Attach one of your own images or a [public source pose](../examples/README.md). An example request is “One downward hammer attack facing the camera, 8 frames at 150 ms. Quote it first. Keep the hammer in the same hand and preserve the pixel style.” For a sequence you can say “Camina de perfil, gira hacia mí y ataca”.

The agent records the quote and your authorized cap, reuses verified existing guides or clips when appropriate, and reviews the source motion before cleanup. Reopening the recorded job preserves its identity and allowance. Play the exported GIF at game size and inspect the contact, the grip and the loop or recovery. [Quality checks](STATUS.md) · [Budget and recovery](../references/task-budget-and-corrections.md)
