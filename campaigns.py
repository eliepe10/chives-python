"""Find campaign folders and read their local configuration."""

import runpy
from copy import deepcopy
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent


def discover_campaigns(base_dir=None):
    base_dir = Path(base_dir) if base_dir is not None else PROJECT_DIR
    print(f'DEV: campaigns says: "Looking for campaign folders in {base_dir}."')
    folders = sorted(
        (
            folder for folder in base_dir.iterdir()
            if folder.is_dir() and not folder.name.startswith(".")
            and (
                (folder / "filter_config.py").is_file()
                or (folder / "qualification_logic.md").is_file()
                or any(folder.glob("*_qualification_logic.md"))
            )
        ),
        key=lambda folder: folder.name.casefold(),
    )
    print(f'DEV: campaigns says: "Found {len(folders)} campaign folder(s)."')
    return folders


def resolve_campaign(campaign=None, *, base_dir=None):
    base_dir = Path(base_dir) if base_dir is not None else PROJECT_DIR
    if campaign is not None:
        folder = Path(campaign).expanduser()
        if not folder.is_absolute():
            folder = base_dir / folder
        folder = folder.resolve()
        if not folder.is_dir():
            raise ValueError(f"Campaign folder not found: {folder}")
        print(f'DEV: campaigns says: "Selected campaign: {folder.name}."')
        return folder
    folders = discover_campaigns(base_dir)
    if len(folders) == 1:
        print(f'DEV: campaigns says: "One campaign on the menu. Selecting {folders[0].name}."')
        return folders[0]
    if not folders:
        raise ValueError(
            "No campaign folders found. Use --campaign FOLDER to select one."
        )
    names = ", ".join(folder.name for folder in folders)
    raise ValueError(f"Choose a campaign with --campaign FOLDER. Available: {names}")


def qualification_logic_path(campaign_dir):
    folder = Path(campaign_dir)
    generic = folder / "qualification_logic.md"
    if generic.is_file():
        print(f'DEV: campaigns says: "Using qualification rules: {generic}."')
        return generic
    # Accept existing campaign-prefixed filenames without hardcoding a person.
    legacy = sorted(folder.glob("*_qualification_logic.md"))
    if len(legacy) == 1:
        print(f'DEV: campaigns says: "Using qualification rules: {legacy[0]}."')
        return legacy[0]
    if len(legacy) > 1:
        raise ValueError(
            f"Multiple qualification files in {folder}. Use qualification_logic.md "
            "to identify the campaign rules."
        )
    raise FileNotFoundError(f"Campaign qualification rules not found in {folder}")


def load_filter_segments(campaign_dir):
    """Load named searches, or wrap a legacy FILTERS mapping as 'default'."""
    path = Path(campaign_dir) / "filter_config.py"
    print(f'DEV: campaigns says: "Loading campaign filters from {path}."')
    try:
        config = runpy.run_path(str(path))
    except Exception as exc:
        raise ValueError(f"Could not load filter configuration in {path}: {exc}") from exc
    if "SEARCH_FILTERS" in config:
        segments = config["SEARCH_FILTERS"]
        if not isinstance(segments, dict) or not segments or not all(
            isinstance(name, str) and name.strip() for name in segments
        ):
            raise ValueError(f"SEARCH_FILTERS must be a nonempty dictionary with nonempty string names in {path}")
    elif "FILTERS" in config:
        segments = {"default": config["FILTERS"]}
    else:
        raise ValueError(f"Define SEARCH_FILTERS or a FILTERS dictionary in {path}")
    for name, filters in segments.items():
        if not isinstance(filters, dict) or not all(isinstance(key, str) for key in filters):
            raise ValueError(f"Filters for {name!r} must be a dictionary with string keys in {path}")
    print(f'DEV: campaigns says: "Loaded {len(segments)} search segment(s). Filters are ready to roll!"')
    return deepcopy(segments)


def select_filters(segments, segment=None):
    """Select one search; never combine separate segment constraints."""
    if segment is None:
        if len(segments) != 1:
            raise ValueError(
                "Choose a search segment with --segment NAME (API: segment). Available: "
                + ", ".join(segments)
            )
        segment = next(iter(segments))
    if segment not in segments:
        raise ValueError(f"Unknown search segment: {segment}. Available: {', '.join(segments)}")
    print(f'DEV: campaigns says: "Selected search segment: {segment}."')
    return deepcopy(segments[segment])


def load_filters(campaign_dir, segment=None):
    """Return one segment's filters; single-search campaigns need no selection."""
    return select_filters(load_filter_segments(campaign_dir), segment)


def add_campaign_arguments(parser):
    parser.add_argument(
        "--campaign", metavar="FOLDER",
        help="Campaign folder, relative to the project or an absolute path",
    )
    parser.add_argument(
        "--list-campaigns", action="store_true", help="List campaign folders and exit",
    )


def print_campaigns(base_dir=None):
    folders = discover_campaigns(base_dir)
    if not folders:
        print('DEV: campaigns says: "No campaign folders found."')
    for folder in folders:
        print(f'DEV: campaigns says: "Available campaign: {folder.name}"')
