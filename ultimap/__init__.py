import os

# numpy's maths library starts a thread per core that spins while idle: matching ten minimaps a second through it used
# several cores to save a few milliseconds. Set before numpy is first imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
