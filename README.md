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

## Run on Windows

1. Install Python 3.11 or newer from python.org and enable the Python PATH option.
2. Extract/clone this repository on the main PC (or the only checkout PC in a one-till setup).
3. Before disconnecting the market PC from the internet, run `prepare_offline_packages.bat` on a Windows PC with internet access and the same Python version/architecture. Copy the generated `wheelhouse` folder with the full Hasapla folder. Then run `start_hasapla.bat`; it installs only from the local wheelhouse and never attempts an online package download.
4. The browser opens. Create your own administrator username and a unique password of at least 12 characters. This is a one-time setup; the password hash is stored in the local database, not in the source code.
5. Add products from ADMIN on the market PC. Enter each product name, unique barcode, price and opening stock. Set Unit to `Kilogram (weighed)` for loose produce; enter price per kg and opening stock in kg. In KASSA, choose `Weighed item label`, select the produce, enter the weight measured on the separate scale, then print the generated barcode label. Scan that label at checkout; it can be used only once. A USB barcode scanner that types into the focused barcode field is supported.
6. If the PC was off and you recorded sales on paper, open Admin → Sales history → Enter manual sale. Enter the original sale date, payment type, each product and quantity, then save. Hasapla adds the transaction to sales history, marks it as Manual, and deducts the sold quantities from stock. Enter each separate receipt as a separate manual sale; check stock first so the same sales are not entered twice.
7. To start Hasapla automatically at every Windows sign-in, double-click `install_autostart.bat` once. Keep the Hasapla folder in the same location. Windows will launch the server and open the local browser when that account signs in.
8. For a single till, choose KASSA on the market PC. For multiple tills, connect the other devices to the same private LAN and use the main PC's local IP address as described above.

The database and configuration are stored outside the repository:

- Windows: `%LOCALAPPDATA%\\Hasapla\\data\\hasapla.sqlite3`
- Other systems: `~/.local/share/Hasapla/data/hasapla.sqlite3`

Do not delete the data directory. The repository does not contain live store data. Reinstalling or updating the application does not require deleting this data folder; keep it to preserve products, users and sales.

## Phone access on the same private LAN

Find the main PC's private IPv4 address (for example, with `ipconfig` on Windows), then open:

`http://<MAIN-PC-IP>:8765`

Choose ADMIN and sign in. The phone uses the main PC's database; it is not a separate offline database. Product creation and new user creation are restricted to the Admin interface opened locally on the main PC. Phone access is intended only for a trusted private network.

## Build a Windows executable

Run `build_windows.bat`. The executable is written to `dist\\Hasapla.exe`. The source-folder run method is recommended until the app has been tested on the actual store PC.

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

The public internet can be unavailable indefinitely while the local register continues to operate. Features that inherently require external services (for example, remote cloud backup, bank-terminal authorization, online product feeds or tax-authority submission) are not part of this build and cannot be claimed as available offline. Confirm local fiscal and payment requirements before commercial deployment.
