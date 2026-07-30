import models

from miniorm import makemigrations, migrate


def main() -> None:
    operations = makemigrations()
    print("Detected migrations:", operations)

    applied = migrate()
    print("Applied migrations:", applied)


if __name__ == "__main__":
    main()


