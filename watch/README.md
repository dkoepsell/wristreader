# The watch app

A Connect IQ watch app (Monkey C). You build it yourself with Garmin's free SDK.

## Build

1. Install the [Connect IQ SDK](https://developer.garmin.com/connect-iq/sdk/) with the SDK
   Manager, and download the device(s) you want to build for (SDK Manager > Devices).
   Java 17 or newer is needed.
2. Make a developer key once:
   ```sh
   openssl genrsa -out developer_key.pem 4096
   openssl pkcs8 -topk8 -inform PEM -outform DER -in developer_key.pem -out developer_key -nocrypt
   ```
   Keep it private and keep it: updates to an installed app must be signed with the same key.
3. Give your copy its own app id: replace the `id` in `manifest.xml` with 32 hex digits
   (`python -c "import uuid;print(uuid.uuid4().hex)"`).
4. Build, from this folder:
   ```sh
   # one device, for copying over USB
   monkeyc -f monkey.jungle -d instinct3solar45mm -y developer_key -o bin/WristReader.prg
   # every device in the manifest, for the Connect IQ store / beta upload
   monkeyc -f monkey.jungle -e -r -y developer_key -o bin/WristReader.iq
   ```
   VS Code with Garmin's Monkey C extension does the same from its command palette, and
   runs the simulator.

## Install

**As a private beta app (recommended).** Upload `bin/WristReader.iq` as a beta app at the
[Connect IQ developer dashboard](https://apps.garmin.com/developer/). Only you can see it.
Install it from the link the dashboard gives, then in Garmin Connect on your phone open the
app's settings and enter your server's HTTPS address and token.

**Over USB.** Copy `bin/WristReader.prg` to the watch's `GARMIN/APPS` folder. Garmin
Connect can't edit settings for apps installed this way, so put your address and token in
`resources/properties/properties.xml` before building:

```xml
<property id="serverUrl" type="string">https://your-address</property>
<property id="token" type="string">your-token</property>
```

and tell git not to pick that change up: `git update-index --skip-worktree resources/properties/properties.xml`.

## Other watches

Layout and type are designed for a 176-pixel screen and scaled for others. Fonts for each
screen size live in `resources-round-<size>x<size>/fonts`; `tools/genfonts.py` makes them
(see its header to add a size). To try another watch, add its product id to `manifest.xml`,
make fonts for its screen size if they aren't there yet, and build. Watches without a
subscreen show progress on a line across the top instead.

The app needs Connect IQ API 4.0 or newer.
