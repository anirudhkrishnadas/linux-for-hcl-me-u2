# A card for children

The idea is simple. Parents prepare an SD card with a small system that shows only a few chosen things: some films, music, photos, perhaps drawing or learning programs. With the card in, the tablet starts that system (on the HCL ME U2 only while you hold two buttons, see Way 1). Without it, the normal system should start as before. That is the aim, not a promise: test it on your own tablet before you give it to a child.

I have not built a children's version. This page is a plan and some advice for people who want to try.

## Is it a good idea?

Yes, for a young child and a spare tablet. There is no app shop, and the parent decides what is on the card. If it stays offline, no advertising comes in from the internet.

It is not a lock, though. **When the card comes out, the limits come out with it.** A child who learns this has the normal tablet in their hands. So the card helps a parent who is nearby. It does not replace one, and no software can promise that a child will never see something unsuitable.

If you only want time limits and app approval on an ordinary Android tablet or iPad, use what is built in (Google Family Link, Apple Screen Time). It is less work and gets security updates.

## Limit the normal side too

- Put a PIN on the normal system, one the child does not know.
- Set up a child account there as well, with its own limits.
- Close the card slot with a case or tape, and keep the card yourself when it is not in use. A small card or a piece of tape can be swallowed, so keep both away from small children.
- On a PC-type tablet, set a firmware password and fix the start order, so that nobody can start from another stick.
- Turn on filtering in your home router. It then covers most devices on your home WiFi, but not mobile data or a phone hotspot.

## Way 1: on the HCL ME U2

On this tablet the card system starts only with Power and Volume Down held together. **Pressing Power alone starts the normal Android, even with the card in.** So here the card is a choice, not a limit, and the normal side needs its own PIN.

The interface has no web browser and no app shop, which helps, but it is not a finished children's system.

- Put only the films, music and photos you have chosen on the card.
- Allow only the pages you want. Add this as the first line of `launch` in `interface/main.py`. It also blocks Settings, which can be opened from several places:

  ```python
  if k not in ('video', 'music', 'photos'):
      return
  ```

- Then take the other tiles off the home screen, in `interface/home.py`: the names in the lists, and the two `row(...)` calls for messages and the shopping list in `Home.draw()`. Do not delete entries from `APPS` in `theme.py`, because the home screen stops working without them.
- Make these changes before you build `root.img`, and use that same image as `root.prev.img`. After three interrupted starts the tablet uses the spare system, and an older spare has no limits.
- Do not join WiFi at all. Films, music and photos work without it. Radio, weather, messages and system updates do not.
- Leave the Messages page out. The ntfy service has an age limit, and anyone who knows the address can write to the tablet.
- The USB port gives full access to the system from any PC. Delete `start adbd` in `boot/init.rc` before you build the start-up file.
- The card is an ordinary FAT32 card. Any PC or phone can put other files on it.

The kernel is from 2010 and gets no security fixes. Without WiFi that matters much less. For a child I would keep it offline.

## Way 2: Debian on a tablet that supports it

This is the better way for an older child who needs the internet. It works on many Windows tablets with an Intel or AMD chip, on some Surface models, and with Mobian on a PineTab. Newer Debian does not run on the HCL ME U2, because its kernel is too old.

You can install Debian on a USB stick or an SD card instead of the internal disk. Many PC-type tablets start from USB; fewer start from the SD slot, so test that first. Choose the target disk carefully in the installer. The wrong choice erases Windows.

The installer can also put its start-up program on the internal disk, even when Debian itself goes on a stick. Then the tablet may not start normally without the stick. Make a full backup and a Windows recovery stick first.

**1. Two accounts.** One for the parent, with administrator rights. One for the child, without. The child must not know the parent's password and must not be in the `sudo` group.

**2. Time limits.** `timekpr-next` is in Debian 13. It sets hours per day and the times when the child may log in.

```sh
sudo apt install timekpr-next
```

**3. Which programs.** Debian also has `malcontent-gui`, the parental controls for GNOME. Debian's own description says that it is not a security boundary and that a skilled user can get around it. Treat it as a help, not as a wall.

**4. Websites.** For a young child, allow a short list and block everything else. Firefox reads such rules from `/etc/firefox/policies/policies.json`:

```json
{
  "policies": {
    "WebsiteFilter": {
      "Block": ["<all_urls>"],
      "Exceptions": ["https://*.wikipedia.org/*", "https://scratch.mit.edu/*"]
    },
    "DisablePrivateBrowsing": true,
    "BlockAboutConfig": true,
    "DNSOverHTTPS": { "Enabled": false, "Locked": true },
    "InstallAddonsPermission": { "Default": false }
  }
}
```

Open `about:policies` in Firefox to see whether the rules are active, and check the names against [Mozilla's current list](https://firefox-admin-docs.mozilla.org/reference/policies/). The rules count only for Firefox, so remove other browsers. A child could still download one and run it, so mount `/home` and `/tmp` with `noexec` and do not let the child's account install Flatpaks.

**5. A filter for the rest.** Set a family DNS service in your router. Cloudflare's is `1.1.1.3` and `1.0.0.3`; it blocks known malware and adult sites. Filters like this miss things and sometimes block harmless pages. They also end when the child uses a phone hotspot or sets another DNS server.

**6. Updates.** Install `unattended-upgrades` so that security fixes arrive by themselves.

**7. Close the start-up menu.** Set a GRUB password, or anyone can edit the start line and get a root shell. Encrypt the disk during the installation, or the stick can be changed on another PC.

**8. Test it as the child.** Log in with the child's account and try to get out: another browser, a private window, a phone hotspot, a restart without the card. What you find in ten minutes, a child will find in a week.

## Please also

Tell the child what is limited and why. Do not collect more about them than you need. This project sends nothing about its users to me; the services it can use, such as weather or messages, see the tablet's internet address like any website does.

Please do not sell or hand out finished cards. They contain other people's software with its own licence duties, and you could become responsible for what happens. Share the guide instead. Read the [disclaimer](../DISCLAIMER.md) and [THIRD-PARTY.md](../THIRD-PARTY.md) first.
