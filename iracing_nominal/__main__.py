# Guard required: ProcessPoolExecutor workers (protobuf write stream) re-import
# the main module on Windows — without this, each worker would re-run the app.
if __name__ == "__main__":
    from .app import main

    raise SystemExit(main())
