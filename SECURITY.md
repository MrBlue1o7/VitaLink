# Security

Vita Link is a hobby project with a kernel plugin on a game console, so security and safety reports are taken seriously and handled privately.

## Reporting a problem

Use GitHub's private vulnerability reporting for this repository (the **Security** tab, then **Report a vulnerability**).
If that is not available to you, open an issue titled "Security: please contact me" **without any details**, and a
private channel will be arranged.

Please do not post exploit details, crash dumps that contain personal data, or your Vita's IP address in a public issue.

## What counts

- The Deck app opening a network port, reading or writing files outside `~/VitaLink`, or running commands it should not.
- The release archive or a release asset not matching its `SHA256SUMS`.
- The Vita plugin writing to firmware or system partitions, or doing anything the README's safety FAQ says it does not do
  (plugin source and issues: https://github.com/MrBlue1o7/vitastream-vitalink).

## Support

Only the latest release is supported. Vita Link has been tested on one setup so far (see the README's Compatibility table),
so "works on my Vita" is not a guarantee. The software comes with no warranty (see LICENSE).
