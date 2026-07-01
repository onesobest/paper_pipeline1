from pathlib import Path

from paper_web.server import DB_PATH
from paper_web.storage import PaperStore
from paper_web.validate_existing_pdfs import validate_existing_successes


def main():
    store = PaperStore(Path(DB_PATH))
    result = validate_existing_successes(store)
    print(result)


if __name__ == "__main__":
    main()

