"""Run the deterministic master-data seed against DATABASE_URL."""

from app.db.session import make_session_factory
from app.seed.master_data import seed_master_data


def main() -> None:
    session = make_session_factory()()
    try:
        counts = seed_master_data(session)
        print(counts)
    finally:
        session.close()


if __name__ == "__main__":
    main()
