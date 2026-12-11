def main():
    parser = argparse.ArgumentParser(
        description="Select, submit, watch, and download ASF HyP3 InSAR processing jobs."
    )
    parser.add_argument(
        "--csv",
        dest="csv_file",
        default=None,
        help="Path or filename for the input pairs CSV file (defaults to PAIRS_UNION.csv in workDir).",
    )
    parser.add_argument(
        "--workDir",
        "-d",
        dest="work_dir",
        default=None,
        help="Explicit path to working directory (defaults to current working directory).",
    )
    parser.add_argument(
        "--site",
        dest="site",
        default=None,
        help="5-character site code (e.g., BRADY, MAULE).",
    )
    parser.add_argument(
        "--name",
        dest="project_name",
        default="mintpy91",
        help="Project run name label.",
    )
    parser.add_argument(
        "--aord",
        dest="aord",
        default="ASCENDING",
        help="Flight direction: ASCENDING or DESCENDING.",
    )
    parser.add_argument(
        "--type",
        dest="burst_or_slc",
        default="SLC",
        choices=["SLC", "BURST"],
        help="Job product type.",
    )
    parser.add_argument(
        "--looks",
        dest="looks",
        default="10x2",
        choices=["10x2", "20x4", "5x1"],
        help="InSAR multi-looking ratio.",
    )

    # Execution Flags
    parser.add_argument(
        "--submit", action="store_true", help="Submit jobs to HyP3 API."
    )
    parser.add_argument(
        "--recover",
        action="store_true",
        help="Recover existing running/completed jobs by project name.",
    )
    parser.add_argument(
        "--download", action="store_true", help="Download completed products."
    )
    parser.add_argument(
        "--unzip", action="store_true", help="Unzip downloaded product archives."
    )
    parser.add_argument(
        "--debug", action="store_true", help="Enable verbose debug mode."
    )

    args = parser.parse_args()

    # Determine Base & Working Directories
    if args.work_dir:
        work_dir = Path(args.work_dir).resolve()
    elif args.site:
        if os.path.isdir("/Volumes/feigl/insar"):
            top_path = Path("/Volumes/feigl/insar")
        elif os.path.isdir("/data/insar"):
            top_path = Path("/data/insar")
        else:
            top_path = Path.home() / "insar"
        work_dir = top_path / args.site / "SDK" / args.aord / args.project_name
    else:
        work_dir = Path.cwd().resolve()

    data_dir = work_dir / "data"
    work_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    os.chdir(work_dir)
    print(f"[INIT] Working Directory: {work_dir}")
    print(f"[INIT] Data Directory:    {data_dir}")

    get_version()

    # Authenticate HyP3
    hyp3 = sdk.HyP3()
    credits_rem = get_remaining_credits_direct(session=hyp3.session)
    print(f"[CREDITS] Available HyP3 Credits: {credits_rem}")

    # Determine CSV Pairs File
    if args.csv_file:
        pairs_file = Path(args.csv_file).resolve()
    else:
        pairs_file = work_dir / "PAIRS_UNION.csv"

    if not pairs_file.exists():
        print(f"[ERROR] Required pairs file '{pairs_file}' does not exist.")
        sys.exit(1)

    pairs_to_submit = load_pairs_csv(pairs_file)
    print(f"[PAIRS] Loaded {len(pairs_to_submit)} pair(s) from {pairs_file.name}")