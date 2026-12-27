# Security

This is a hobby project on a very old tablet. Please read this before you use it.

## What you must know

- **The kernel is from 2010 and gets no security fixes.** Alpine programs can be updated, the kernel cannot. Do not use this tablet for banking, passwords, email or a child's accounts.
- **USB gives full control.** Any computer connected by cable gets a root shell without a password. Use a wall charger or a computer you trust. To switch this off, delete `start adbd` in `boot/init.rc` before you build the start-up file. You then lose the way to repair the tablet over USB.
- **The card is not encrypted.** Anyone who has it can read the WiFi key, the message address, your notes and your messages.
- **Never share a used card or a copy of it.** Once you have joined WiFi or paired a phone, `root.img`, `root.prev.img`, `root.bad.img` and `root.new.img` may all hold private data. "Forget network" does not clean the older copies. If you lose a card, change the WiFi password and make a new message address.

## Messages

Messages go through ntfy.sh, a public service. The random address is the only protection. Anyone who knows it can read your messages, write to you, change the shopping list and make the tablet ring. Messages are not end-to-end encrypted. Do not send secrets, and do not choose an easy address yourself. If a stranger may know the address, use Settings, Messages, Make a new address.

## What protects the tablet

- The firewall blocks connections coming in from the WiFi.
- Programs that read films, music and radio run as a limited user, without access to the card or your private files. This makes an attack harder. It cannot stop an attack on the old kernel.
- Photos and cover pictures are opened without that protection. Use only pictures you trust.
- HTTPS connections check certificates, and Alpine packages are checked by their signature. The time from the internet and `http://` radio stations are not protected.

## Who the tablet talks to

ntfy.sh (messages), Open-Meteo (weather, with the place you chose), pool.ntp.org (time), Alpine's servers (updates) and the radio stations you play. They see your internet address. Nothing is sent to the authors.

## Reporting a problem

Please use "Report a vulnerability" on the Security tab of this repository, not a public issue. Never post your message address, WiFi key, card copy or unread log files. There is no promise of a quick answer.
