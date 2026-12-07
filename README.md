# Hasapla

Hasapla is a local-first supermarket POS and inventory application. The market PC hosts the application and its SQLite database. A phone browser on the same private Wi-Fi can sign in as an administrator and work with the same records.

## Current development build

- Python + Flask + Waitress backend
- SQLite database stored on the market PC
- KASSA checkout mode and password-protected ADMIN mode
- Admin-only product creation from the local PC browser
- Barcode/QR code lookup; USB scanners that type into the focused field are supported
- Product price, stock batches, expiration dates, stock movement history
- Out-of-stock and seven-day expiration alerts
- Cash/card sale recording and printable browser receipt
- Admin user accounts, audit history and manual database backup
- Responsive admin pages for the owner's phone

## Run on Windows

1. Install Python 3.11 or newer from python.org and enable the Python PATH option.
2. Extract/clone this repository on the market PC.
3. Double-click `start_hasapla.bat`.
4. On first run, create the administrator account in the browser opened on the PC.
5. Put the approved store logo at `static/logo.png` before branding/release.
6. Keep the market PC on the store's private Wi-Fi if the phone needs to connect.

The database and configuration are stored outside the repository:

- Windows: `%LOCALAPPDATA%\Hasapla\data\hasapla.sqlite3`
- Other systems: `~/.local/share/Hasapla/data/hasapla.sqlite3`

Do not delete the data directory. The repository does not contain live store data.

## Phone access on the same private Wi-Fi

Find the market PC's private IPv4 address (for example, with `ipconfig` on Windows), then open:

`http://<MARKET-PC-IP>:8765`

Choose ADMIN and sign in. The phone uses the PC-hosted database; it is not a separate offline database. Product creation and new user creation are restricted to the Admin interface opened locally on the market PC. Phone access is intended only for a trusted private network.

## Build a Windows executable

Run `build_windows.bat`. The executable is written to `dist\Hasapla.exe`. The source-folder run method is recommended until the app has been tested on the actual store PC.

## Important release limitations

This repository is a functional development foundation, not a certified or fully deployment-tested retail system. Before using it for live sales, test database recovery, simultaneous use, scanner formats, receipt-printer output, Windows firewall behavior and the owner's phone on the actual network.

The current LAN companion uses HTTP. Do not expose port 8765 to the public internet or use it on public/shared Wi-Fi; credentials and sessions are not protected by TLS. A production deployment needs trusted HTTPS or a private VPN/tunnel with appropriate device controls.

The current build records cash/card payment type but does not connect to a bank terminal. It does not yet implement fiscal receipt/tax compliance, a cash drawer, refunds/voids, scheduled off-device backups, backup restore UI, multi-register synchronization or signed installer updates. Those require store/country-specific decisions and testing.
