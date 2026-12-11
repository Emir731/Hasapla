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
3. Double-click `start_hasapla.bat`. On the first run, it creates a private Python environment and installs the required packages; this first setup needs internet access.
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


## Offline operation and kiosk display

Hasapla's application runtime uses the local Flask server, SQLite database, local CSS/JavaScript and bundled barcode library. Checkout does not need internet after Python and required packages have been installed.

To prepare a Windows PC for an offline first installation:

1. Install Python 3.11 or newer on the target PC while installation media or internet is available.
2. On that same Windows PC and Python version, run `prepare_offline_packages.bat` while connected to the internet. It downloads required Python wheels into `wheelhouse`.
3. Copy the complete Hasapla folder, including `wheelhouse`, to the market PC if prepared elsewhere.
4. Disconnect internet and run `start_hasapla.bat`. It installs only from `wheelhouse` when creating the environment and launches Microsoft Edge in full-screen kiosk mode.
5. Keep the market PC plugged in. Configure Windows power settings so the display and PC do not sleep; the Hasapla idle screen is an in-app display, not a Windows power-management replacement.

The in-app idle display appears after 10 minutes without pointer, keyboard, touch, scroll, click, input or change activity. The first interaction wakes it without activating the control underneath. It shows the Hasapla logo/name and “Developed by Drake” at lower-right.

To prepare offline Python packages, run `prepare_offline_packages.bat` on a Windows PC with Python 3.11+ and internet access. Keep the resulting `wheelhouse` folder with the application. Python itself is not embedded and must be installed before disconnecting from the internet.
