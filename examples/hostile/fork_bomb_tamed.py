# Spawns a child that sleeps; the whole process group must die with the parent.
import os, time
if os.fork() == 0:
    time.sleep(60)
else:
    while True:
        pass
