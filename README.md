# Hasapla

Hasapla is a local-first supermarket POS and inventory application. One market PC can host the application and the authoritative SQLite database. Cashier PCs and the owner's phone connect to that one host over the store's private LAN.

## Current development build

- Python + Flask + Waitress backend
- SQLite database stored on the main market PC
- KASSA checkout mode and password-protected ADMIN mode
- Multiple browser-based cashier terminals can connect to one running host
- Admin-only product creation from the local PC browser
- Barcode/QR code lookup; USB scanners that type into the focused field are supported
- Product price, stock batches, expiration dates, stock movement history
- Out-of-stock and seven-day expiration alerts
- Cash/card sale recording and compact thermal-print receipt
- Per-kilogram products, manual weight entry, one-use Code 128 labels and gram-accurate stock deduction
- Admin user accounts, audit history and manual database backup
- Manual paper-ledger sale entry after power/network interruptions, with stock deduction and a visible Manual label
- Responsive admin pages for the owner's phone

## Choose the installation layout

### One checkout PC

Install and run Hasapla on that checkout PC. The app and database stay on that same computer. No separate server PC or router connection is required for local checkout.

### Multiple checkout PCs

Use a **single main PC as the server**:

1. Install and run Hasapla only on the main PC.
2. Keep its Hasapla server process running during store hours. This PC owns the one database.
3. Connect the main PC and all checkout PCs to the same router or network switch. Ethernet is recommended for fixed checkout stations; Wi-Fi also works on a reliable private network.
4. On each checkout PC, open a browser and visit `http://<MAIN-PC-IP>:8765`, then choose KASSA. The other PCs are clients; they do not need their own Hasapla server or separate database.
5. Give the main PC a reserved/stable local IP address in the router so the cashier PCs can always find it.

The network can be wired, Wi-Fi, or mixed. For example, the main PC can connect to the router by Ethernet while the checkout PCs use that router's Wi-Fi. All devices must be on the same private LAN and able to reach the main PC. Internet access is not required for local checkout once Hasapla is installed.

**Important:** Do not run separate Hasapla server instances against copies of the database on each checkout PC. That would create separate stock and sales records. Do not put the SQLite database file on a shared network drive; all tills must send requests to the one running Hasapla server on the main PC.

## Windows installation — no Python on store computers

1. Download the latest **Hasapla-Windows** artifact from the successful GitHub Actions run (Actions → Hasapla checks → Windows executable → Hasapla-Windows), extract the complete package into a permanent folder on the one main market PC.
2. Double-click `start_hasapla.bat` (or `Hasapla.exe`). It contains the application, Flask server and local browser assets. Python is not required on the market server or on any cashier terminal.
3. On first launch, create the Admin username and a unique password of at least 12 characters on the market PC.
4. On the main PC, open the local address shown by Hasapla. On each additional till, open `http://<MAIN-PC-IP>:8765` in an ordinary browser and choose KASSA. No Hasapla installation, Python, or separate database is needed on those tills.
5. Keep the main PC powered on during store hours and reserve its local IP address in the router. A private router/switch is required for multi-till LAN operation, but public internet is not.
6. The source build script `build_windows.bat` is for developers only; Python is needed only on the build computer, never at the supermarket.

The database and configuration are stored outside the repository:

- Windows: `%LOCALAPPDATA%\\Hasapla\\data\\hasapla.sqlite3`
- Other systems: `~/.local/share/Hasapla/data/hasapla.sqlite3`

Do not delete the data directory. The repository does not contain live store data. Reinstalling or updating the application does not require deleting this data folder; keep it to preserve products, users and sales.


## Automatic off-device backups

- The main Hasapla server creates a verified backup immediately after startup when no valid backup exists, then checks every six hours and creates a new snapshot at least once every seven days.
- Backups are stored outside the live application and database folders: normally `C:\\ProgramData\\Hasapla\\Backups` on Windows. The location can be changed with `HASAPLA_BACKUP_DIR`.
- Each backup folder contains the SQLite database, the Hasapla configuration file needed to preserve the session-signing/device keys, and a manifest with a SHA-256 checksum and table row counts.
- Hasapla runs SQLite's integrity check and compares table row counts before accepting a backup. Failed or incomplete backup attempts are not counted as successful.
- After a new verified backup, automatic cleanup removes verified snapshots older than 30 days, while always keeping at least the two newest verified backups. Unverified folders are never automatically deleted.
- The Admin backup endpoint downloads a newly verified snapshot. Admin can inspect backup status at `/api/admin/backup/status`.
- Keep the backup drive healthy and make a separate periodic copy to a removable drive kept disconnected from the server. A backup on the same physical disk protects against application/database mistakes, but not disk failure, theft, fire or ransomware.
- Restore procedure: stop Hasapla, preserve the current data folder, then copy `hasapla.sqlite3` and `config.json` from a verified backup folder into `%LOCALAPPDATA%\\Hasapla\\data`; restart and verify sales, stock and users before resuming checkout. Test restore on a spare PC before relying on it in production.

The integrity checks prove that a snapshot is internally readable and matches the source table counts at backup time; they cannot prove that a sale was not already missing from the live database before that snapshot was made.
## Phone access on the same private LAN

Find the main PC's private IPv4 address (for example, with `ipconfig` on Windows), then open:

`http://<MAIN-PC-IP>:8765`

Choose ADMIN and sign in. The phone uses the main PC's database; it is not a separate offline database. Product creation and new user creation are restricted to the Admin interface opened locally on the main PC. Phone access is intended only for a trusted private network.

## Build a Windows executable

The GitHub Actions workflow builds a Windows one-file executable automatically. Developers can also run `build_windows.bat` on a Windows build computer. The resulting `dist\\Hasapla.exe` is self-contained; Python is not required on the store server or cashier terminals.

## Important release limitations

This repository is a functional development foundation, not a certified or fully deployment-tested retail system. The sale endpoint takes an SQLite write lock before validating stock, and automated tests verify that two simultaneous tills cannot sell the same final unit. This is a basic concurrency safeguard, not a substitute for extended stress and recovery testing on the actual network and hardware before live use. Also test database recovery, scanner formats, receipt-printer output, Windows firewall behavior and phone access.

The current LAN service uses HTTP. Do not expose port 8765 to the public internet or use it on public/shared Wi-Fi; credentials and sessions are not protected by TLS. Keep the service limited to a trusted private LAN. A production deployment needs trusted HTTPS or a private VPN/tunnel with appropriate device controls.

The current build records cash/card payment type but does not connect to a bank terminal. It does not yet implement fiscal receipt/tax compliance, a cash drawer, scheduled off-device backups, backup restore UI, synchronization between separate server installations or signed installer updates. Partial sale returns are recorded with a return reason and optional stock restocking; actual cash/card refund execution is still performed outside Hasapla. Those require store/country-specific decisions and testing.


## Weighed produce and printers

- Loose produce is configured as `Kilogram (weighed)`. Stock is stored internally in whole grams.
- The cashier weighs the package on a separate scale, chooses the product, and enters kg to three decimal places. Hasapla calculates the price and creates a unique one-use Code 128 label.
- The label print layout is 58 mm and uses the installed Windows printer driver. This is browser printing, not direct printer-language integration.
- The customer receipt is formatted for compact thermal printing.
- Admin can record partial returns from sales history. Each sale line is limited to the remaining unreturned quantity; weighed packages are returned as a complete label item. Returned goods are added back to inventory only when the admin explicitly checks the restock option. Select the installed 58 mm or 80 mm printer profile in the browser print dialog and test alignment first.
- Fiscal certification, tax authority integration, payment terminal integration and cash drawer control are not included or certified; confirm local requirements before commercial use.


## Offline-first operation and kiosk display

The checkout is designed to run entirely on the market's local PC and private LAN. During normal use the application does not call cloud APIs, CDNs, remote JavaScript hosts or hosted databases. Browser assets and the barcode generator are stored locally; Flask and SQLite run on the market PC. Public internet is not required for login, product lookup, barcode scanning, weighed labels, checkout, stock changes, sales history, returns or local database backups.

Internet may remain connected if the store has it, but it is not a requirement for checkout. This build does not currently include cloud synchronization, remote payment processing or automatic cloud backup. GitHub source updates and downloading Python installation packages are maintenance tasks, not runtime services.

### Prepare the market PC before taking it offline

1. Install Python 3.11 or newer on the market PC while internet or installation media is available. Python itself is not bundled in the repository.
2. On a Windows PC with the same Python version and architecture as the market PC, extract the complete Hasapla repository and run `prepare_offline_packages.bat` while internet is available. This downloads the runtime wheels into `wheelhouse`.
3. Copy the entire Hasapla folder, including `wheelhouse`, to the market PC. Keep the folder in a permanent location.
4. Disconnect public internet if the supermarket has no connection, then run `start_hasapla.bat`. The launcher installs dependencies only from the local `wheelhouse`; it never tries to download packages online. If the wheelhouse is missing, it stops and explains what is missing.
5. Create the first Admin account and add products. All records are stored in the local SQLite database under the Hasapla data directory.
6. For multiple tills, connect all tills to the same router or network switch. The router does not need internet access; it only needs to provide a working private LAN. Keep one market PC as the only Hasapla server/database host.
7. Keep the server PC powered on and configure Windows not to sleep during business hours. The 10-minute Hasapla idle screen is an in-app display, not a Windows sleep-prevention setting.

### Idle brand screen

After 10 minutes without keyboard, touch, pointer, scroll, click, input or change activity, Hasapla shows its local logo and name full-screen. The lower-right credit reads **Developed by Sanjar Osmanov**. The first deliberate interaction wakes the register without activating the control underneath. The launcher opens Microsoft Edge in kiosk/full-screen mode when Edge is installed; otherwise it uses the default browser.

The public internet can be unavailable indefinitely while the local register continues to operate. Weekly local backups run on the main server without internet access. Features that inherently require external services (for example, remote cloud backup, bank-terminal authorization, online product feeds or tax-authority submission) are not part of this build and cannot be claimed as available offline. Confirm local fiscal and payment requirements before commercial deployment.
