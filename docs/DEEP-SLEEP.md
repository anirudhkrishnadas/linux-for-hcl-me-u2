# Deep sleep on a 2.6.34 vendor kernel

With the screen locked, my tablet went from 99 % to 41 % in 5 hours and 46 minutes. The screen was off, but the processor and the WiFi never slept: the WiFi driver alone caused about 16,000 interrupts a second. Turning WiFi off by itself saved almost nothing.

What helped was real suspend to RAM. The kernel can do it, and HCL's suspend firmware is still in memory when Linux starts from the card. With it, my tablet went from 49 % to 16 % in 36 hours, locked and looking for messages every 15 minutes. That is under 1 % an hour, against about 10 % before. It is one measurement on one old battery, and the percentage is not exact: the power chip's own current counter showed only about half as much use.

The code is in `interface/nap.py`. In short:

1. The screen is locked, the tablet runs on battery and nothing plays. Wait 30 seconds.
2. Take the WiFi driver out (`rmmod`). Left in, it comes back only together with the screen.
3. Set an alarm in the clock chip, then **read it back**.
4. Release the wake lock. The kernel suspends.
5. Wake by the Lock button or the alarm. Take the wake lock again at once.
6. Correct the clock, load the WiFi driver, look for messages, sleep again.

## What went wrong on the way

**The clock chip sometimes gives nonsense.** About 30 % of the readings were 0, and a few came back as the year 2106. Two readings must agree before the code believes them.

**Setting an alarm can fail without an error.** If the kernel reads a 0 at that moment, no alarm is set, and the tablet sleeps until somebody presses the button. The kernel prints the chip's registers when you read `/sys/class/aml_rtc/rtc_reg_log`, and `nap.py` checks the alarm there.

**After waking there is about half a second.** Then the kernel sleeps again, this time without an alarm. The waiting thread runs with real-time priority so that it gets the wake lock in time. musl's `sched_setscheduler` does nothing, so the code makes the system call itself.

**The clock is often wrong after waking.** The kernel does not always add the time slept, so the code takes it from the clock chip. `CLOCK_MONOTONIC` does not count sleep at all, and every waiting timer has to be moved.

**A USB cable to a PC keeps it awake.** Test on battery, or switch the USB side off in a script that surely switches it on again.

## Results

In one test the tablet slept and woke 22 times in 14 minutes. Memory use and the number of open files stayed the same. WiFi was usually back after 8 to 15 seconds, and once it took 44. An alarm rang half a second after the minute, straight out of sleep.

The price is that a message can come up to 15 minutes late on battery. Settings, Battery changes that time or turns deep sleep off.
