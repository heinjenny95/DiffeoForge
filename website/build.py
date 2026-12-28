"""Assemble the static website using either the public guide or an external tutorial."""

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
GUIDE = "https://github.com/heinjenny95/DiffeoForge/blob/main/docs/PUBLIC_REFERENCE_WALKTHROUGH.md"
SCREENS = {
    "hero": ("visualization", "Shape variation along PC1 in the synthetic example."),
    "import_figure": ("inputs", "Input checks for the five synthetic subjects and their template."),
    "align_figure": ("alignment", "Six synthetic surfaces aligned using four landmarks."),
    "pilot_figure": ("methods", "Current and Varifold fits to the same synthetic specimen."),
    "atlas": ("results", "Five synthetic subjects in the PC1 and PC2 score plot."),
    "explore": ("visualization", "Modelled shapes along the first principal component."),
}


def render(name, **values):
    source = (HERE / "templates" / f"{name}.html").read_text(encoding="utf-8")
    return Template(source).substitute(values).strip()


def write(path, content):
    path.write_text(content + "\n", encoding="utf-8", newline="\n")


def synthetic_guide(assets):
    """Use only the reference screenshots already tracked in the repository."""
    parts = {
        "tutorial_url": GUIDE,
        "scripts": "",
        "timing": "",
        "mark_link": "mark specific regions",
        "downloads": (
            '<div class="resource"><h2>Tutorial</h2><div class="files">'
            f'<a href="{GUIDE}">Synthetic surfaces</a></div></div>'
        ),
        "step1": "",
        "step2": "",
        "step3": "",
    }
    for key, (screen, caption) in SCREENS.items():
        name = f"first-use-{screen}.png"
        shutil.copyfile(PROJECT / "docs" / "images" / name, assets / name)
        parts[key] = render("screenshot", image=name, caption=caption)
    parts["hero"] = '<div class="specimen">' + parts["hero"] + "</div>"
    parts["atlas"] = render(
        "step",
        number=4,
        heading="Estimate the atlas",
        description=(
            "Review the reconstructions before running principal component analysis "
            "(PCA). Select a point in the score plot to inspect the corresponding specimen."
        ),
        figure=parts["atlas"],
    )
    parts["explore"] = render(
        "step",
        number=5,
        heading="Examine shape variation",
        description=(
            "Compare modelled shapes along each principal component. Displacement maps "
            "show where the surfaces differ from the mean."
        ),
        figure=parts["explore"],
    )
    return parts


def checked_file(folder, name, digest):
    source = folder / name
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-]+\.[a-z0-9]+", name)
        or source.resolve().parent != folder.resolve()
    ):
        raise ValueError(f"Expected a single filename in the example bundle: {name}")
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Example checksum mismatch for {name}")
    return source


def worked_example(out, folder, icons):
    """Use a trusted local export. It contains executable viewer data and HTML."""
    example = json.loads((folder / "example.json").read_text(encoding="utf-8"))
    body = checked_file(folder, "tutorial-body.html", example["tutorial_sha256"]).read_text(
        encoding="utf-8"
    )
    write(out / "tutorial.html", render("tutorial", icons=icons, tutorial=body))
    for name in ("viewer.js", "overlay.js", "morphospace.js"):
        shutil.copyfile(HERE / "static" / name, out / name)
    parts = {
        "tutorial_url": "tutorial.html",
        "scripts": render("scripts"),
        "downloads": render("downloads"),
        "mark_link": render("mark-link"),
        "timing": example["timing"],
    }
    for i, panel in enumerate(("import", "align", "pilot"), 1):
        parts[panel + "_figure"] = render(panel, **example)
        parts[f"step{i}"] = f'<a href="tutorial.html#step{i}">Tutorial, step {i}</a>'
    for panel in ("hero", "atlas", "explore"):
        parts[panel] = render(panel, **example)
    page = render("index", icons=icons, **parts)
    # Copy only files referenced by this build, regardless of other local exports.
    references = set(re.findall(r'(?:src|href|poster)="assets/([^"]+)"', page + body))
    references.discard("logo.png")
    if references != example["files"].keys():
        raise ValueError("The tutorial manifest must match the media referenced by the site.")
    for name in sorted(references):
        source = checked_file(folder / "assets", name, example["files"][name])
        shutil.copyfile(source, out / "assets" / name)
    return page


def build(output, example=None):
    """Always use a fresh destination so an earlier example cannot leak into a later build."""
    output = output.resolve()
    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    if example is not None and (
        output.is_relative_to(PROJECT) or example.resolve().is_relative_to(PROJECT)
    ):
        raise ValueError("Keep the tutorial bundle and its output outside the checkout.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        out = Path(temp) / "site"
        assets = out / "assets"
        assets.mkdir(parents=True)
        for name in ("ui.js", "style.css"):
            shutil.copyfile(HERE / "static" / name, out / name)
        for name in (
            "dm-sans.woff2",
            "source-serif-4.woff2",
            "DM-Sans-license.txt",
            "Source-Serif-license.txt",
            "Lucide-license.txt",
            "octicons-license.txt",
        ):
            shutil.copyfile(HERE / "static" / "assets" / name, assets / name)
        shutil.copyfile(
            PROJECT / "src/diffeoforge/desktop/assets/app-icon.png", assets / "logo.png"
        )
        icons = (HERE / "templates/icons.svg").read_text(encoding="utf-8").strip()
        if example is None:
            page = render("index", icons=icons, **synthetic_guide(assets))
        else:
            page = worked_example(out, example, icons)
        write(out / "index.html", page)
        (out / ".nojekyll").touch()
        out.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the static site")
    parser.add_argument(
        "--example", type=Path, help="Optional trusted tutorial bundle outside the checkout"
    )
    args = parser.parse_args()
    build(args.output, args.example)
