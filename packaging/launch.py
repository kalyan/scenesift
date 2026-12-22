"""Entry point for packaged builds."""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from vsa.launcher import main

    main()
