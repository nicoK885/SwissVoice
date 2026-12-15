# Security and privacy

Please report a security issue privately. Use **Security → Report a vulnerability** if available. If it is unavailable, ask @nicoK885 for a private channel in a new issue with only the title “Private security contact requested”. Keep details out of public threads.

Include the commit, browser and OS versions, expected behaviour, impact and a minimal reproduction with synthetic data. Remove identifying paths, addresses, headers and screenshots of personal content. If a credential was shared, revoke it before following up.

## Running SwissVoice

- Keep the default loopback binding. For phone access follow the [private HTTPS guide](docs/IPHONE_ACCESS.md). Set an independent access token and restrict network access. Anyone with the shared token can access the same history.
- Leave cloud providers off for sensitive recordings. Optional text correction can transmit transcript text separately. Only use recordings you are entitled to process.
- Deleting audio and clearing history are separate operations. Check the retention settings and remove private exports and backup copies separately. Keep fixture providers disabled outside tests.
