# Requirements Document

## Introduction

Deco Dashboard is a standalone web site that runs as a Docker container on a Raspberry Pi (Raspbian 12 bookworm, 32-bit armv7l). Its backend service connects to a TP-Link Deco mesh network, reads the connected client devices, and shows the top 10 devices ranked by their average bandwidth over the last 60 seconds. The project also provides a devcontainer so that development, tests, and tooling run in an isolated container with minimal approval prompts.

## Glossary

- **Dashboard**: The complete application, made up of the Backend and the Frontend.
- **Backend**: The Python service that talks to the Deco_Mesh and exposes an HTTP API.
- **Frontend**: The static web page, served by the Backend, that displays the Top_Devices list.
- **Deco_Mesh**: The user's TP-Link Deco mesh network, reached through the main Deco unit on the local network.
- **Deco_Client**: The component of the Backend that authenticates to and queries the Deco_Mesh.
- **Device**: A client connected to the Deco_Mesh, with a name, MAC address, and upload and download rates.
- **Bandwidth**: The sum of a Device's current upload rate and download rate, in bytes per second.
- **Top_Devices**: The list of up to 10 Devices with the highest Ranking_Value, in descending order.
- **Ranking_Value**: A Device's average Bandwidth over its Stats_Window. If the Device has no Samples in its Stats_Window, its current Bandwidth.
- **Config**: Settings supplied through environment variables or an environment file, including the Deco_Mesh address and credentials.
- **Sample**: One Device's upload rate, download rate, and Bandwidth as read in a single successful poll, with the time of that poll.
- **Stats_Window**: The most recent 60 seconds of Samples for a Device.
- **Rate_Stats**: The minimum, maximum, and time-weighted average of a Device's upload rate, download rate, and Bandwidth over the Stats_Window.
- **Deco_Unit**: One physical Deco in the Deco_Mesh (the main unit or a satellite), identified by its nickname.
- **Connection**: How a Device is attached to the Deco_Mesh: wired, Wi-Fi 2.4 GHz, or Wi-Fi 5 GHz.
- **Network_Totals**: The number of Devices reported online and the sum of their upload rates, download rates, and Bandwidth.
- **Compact_Page**: The Frontend page at `/compact`, for small frames such as a 460x285 px iframe in another dashboard. It runs in old browsers.
- **Full_Page**: The Frontend page at `/`, for normal browser windows. It can use the features of current browsers.
- **Card_Layout**: The Full_Page layout for narrow screens, in which each Device is shown as a card instead of a table row.
- **Devcontainer**: The development container defined under `.devcontainer/` for this project.
- **Pi**: The Raspberry Pi (Raspbian 12 bookworm, 32-bit armv7l, Docker installed) that hosts the Dashboard.
- **Container_Image**: The Docker image built from the project Dockerfile, targeting `linux/arm/v7`.

## Requirements

### Requirement 1: Top 10 devices by bandwidth

**User Story:** As a home network owner, I want to see the 10 devices using the most bandwidth, so that I can find what is loading my network.

#### Acceptance Criteria

1. WHEN the Backend receives a request for Top_Devices, THE Backend SHALL return at most 10 Devices.
2. THE Backend SHALL order the Top_Devices by Ranking_Value in descending order.
3. THE Backend SHALL include the name, MAC address, upload rate, download rate, and Bandwidth for each Device in Top_Devices.
4. IF the Deco_Mesh reports fewer than 10 Devices, THEN THE Backend SHALL return all reported Devices.
5. IF two Devices have equal Ranking_Value, THEN THE Backend SHALL order them by MAC address in ascending order.

### Requirement 2: Deco mesh data retrieval

**User Story:** As a home network owner, I want the Backend to read data from my Deco mesh, so that the figures reflect my real network.

#### Acceptance Criteria

1. WHEN the Backend starts, THE Deco_Client SHALL authenticate to the Deco_Mesh using the address and credentials in Config.
2. WHEN the Backend needs Device data, THE Deco_Client SHALL retrieve the client list with current upload and download rates from the Deco_Mesh.
3. IF the Deco_Mesh session expires, THEN THE Deco_Client SHALL authenticate again and retry the request once.
4. IF the Deco_Mesh is unreachable or rejects the credentials, THEN THE Backend SHALL return an error response that identifies the failure category without including credentials.
5. THE Backend SHALL poll the Deco_Mesh at an interval set in Config, with a default of 5 seconds.
6. THE Backend SHALL serve cached Device data to requests between polls, so that request volume does not increase load on the Deco_Mesh.

### Requirement 3: Live web page

**User Story:** As a home network owner, I want a web page that updates on its own, so that I can leave it open on a screen.

#### Acceptance Criteria

1. WHEN a user opens the Dashboard root URL, THE Frontend SHALL display the Top_Devices list.
2. WHILE the Frontend page is open, THE Frontend SHALL refresh the Top_Devices list at the polling interval reported by the Backend.
3. THE Frontend SHALL display rates in human-readable units (for example KB/s or Mbit/s).
4. IF the Backend returns an error or cannot be reached, THEN THE Frontend SHALL show an error message and keep the last successfully loaded list visible.
5. THE Frontend SHALL show the time of the last successful update.

### Requirement 4: Credential safety

**User Story:** As a home network owner, I want to keep my Deco credentials safe, so that they are not exposed on my network.

#### Acceptance Criteria

1. THE Backend SHALL read the Deco_Mesh address and credentials only from Config.
2. THE Backend SHALL exclude credentials from logs, API responses, and error messages.
3. THE Dashboard repository SHALL exclude the environment file that holds credentials from version control.
4. IF a required Config value is missing at startup, THEN THE Backend SHALL exit with a message naming the missing setting.

### Requirement 5: Raspberry Pi deploymen

**User Story:** As a home network owner, I want to run the Dashboard on my Raspberry Pi, so that it is always available on my network.

#### Acceptance Criteria

1. THE Dashboard SHALL run on the Pi as a Docker container built from a Container_Image for `linux/arm/v7`.
2. THE Dashboard SHALL provide a Dockerfile and a Compose file that start the Dashboard with Config supplied from an environment file.
3. THE Dashboard SHALL be installable and startable on the Pi with a documented command sequence.
4. WHEN the Pi restarts, THE Dashboard SHALL start automatically.
5. THE Backend SHALL listen on a port and bind address set in Config.
6. THE Backend SHALL provide a health endpoint that returns a success status while the service is running.

### Requirement 6: Devcontainer

**User Story:** As a developer, I want a devcontainer, so that Kiro can build, run, and test the project in a container without repeated approval prompts.

#### Acceptance Criteria

1. THE Devcontainer SHALL be defined in `.devcontainer/devcontainer.json` using a Debian-based image.
2. THE Devcontainer SHALL include Python, pip, git, and the dependencies needed to run the Backend and its tests.
3. WHEN the Devcontainer is created, THE Devcontainer SHALL install the project dependencies automatically.
4. THE Devcontainer SHALL forward the Backend port to the host.
5. THE Devcontainer SHALL provide a mock Deco_Mesh server so that the Dashboard runs without a real Deco_Mesh.
6. THE Devcontainer SHALL pass Config values through an environment file that is not committed to version control.

### Requirement 7: Automated tests

**User Story:** As a developer, I want automated tests, so that I can change the code with confidence.

#### Acceptance Criteria

1. THE Dashboard SHALL include automated tests that run in the Devcontainer without a real Deco_Mesh.
2. THE Dashboard SHALL include tests for ranking, tie-breaking, and the 10-device limit.
3. THE Dashboard SHALL include tests for Deco_Client error handling using a mocked Deco_Mesh.

### Requirement 8: Rate statistics over a 60-second window
**User Story:** As a home network owner, I want the minimum, maximum, and average rate of each device over the last minute, so that I can tell a short burst from sustained use.
#### Acceptance Criteria
1. WHEN a poll succeeds, THE Backend SHALL record one Sample for each Device the Deco_Mesh reports, keyed by MAC address.
2. THE Backend SHALL discard Samples older than 60 seconds.
3. THE Backend SHALL calculate Rate_Stats for each Device from the Samples in its Stats_Window.
4. THE Backend SHALL calculate the average as a time-weighted average, in which each Sample is weighted by the time since the previous Sample for that Device.
5. IF the time between two consecutive Samples for a Device exceeds twice the polling interval, THEN THE Backend SHALL exclude that gap from the average and SHALL NOT treat it as a zero rate.
6. IF a Device is absent from a poll, THEN THE Backend SHALL record no Sample for it in that poll.
7. THE Backend SHALL include the Rate_Stats and the number of Samples in the Stats_Window for each Device in Top_Devices.
8. THE Backend SHALL serve Rate_Stats from memory, without additional requests to the Deco_Mesh.
9. THE Backend SHALL remove the Samples of a Device when the Device has had no Sample for 60 seconds.
10. THE Frontend SHALL display the Rate_Stats for each Device in Top_Devices, in the same human-readable units as the current rates.

### Requirement 9: Polling resilience
**User Story:** As a home network owner, I want the poller to avoid overloading the Deco or locking me out, so that the dashboard can run unattended.
#### Acceptance Criteria
1. THE Backend SHALL start the next poll only after the previous poll has finished, and SHALL skip any poll times that passed while a poll was running.
2. THE Deco_Client SHALL reuse its authenticated session across polls and authenticate again only when the session expires.
3. IF the Deco_Mesh rejects the credentials, THEN THE Backend SHALL stop authenticating automatically, SHALL keep reporting the `auth_failed` category, and SHALL NOT retry until the Backend restarts.
4. WHEN a poll fails, THE Backend SHALL keep the last successful Device data and the Samples in the Stats_Window, and SHALL report the failure category and the time of the last successful poll.
5. THE Backend SHALL exclude data from a failed poll from Rate_Stats.

### Requirement 10: Separate pages for browsers and the embedded dashboard
**User Story:** As a home network owner, I want a small page for my embedded Pi dashboard and a richer page for my browser, so that the Pi's old browser does not limit what the browser page can do.
#### Acceptance Criteria
1. THE Backend SHALL serve the Full_Page at `/`.
2. THE Backend SHALL serve the Compact_Page at `/compact`.
3. THE Compact_Page SHALL show, for each Device in Top_Devices, the rank, name, download rate, upload rate, and 60-second average Bandwidth, and SHALL show the time of the last update.
4. THE Compact_Page SHALL show 10 Devices in a 460x285 px frame without scrolling.
5. THE Compact_Page SHALL use only JavaScript and CSS features available in the older browser on the Pi kiosk.
6. IF the Backend returns an error or cannot be reached, THEN THE Compact_Page SHALL show an error message that says which of the two happened, and SHALL keep the last successfully loaded list visible.
7. THE Compact_Page SHALL NOT show the MAC address, Network_Totals, Connection, Deco_Unit, or the minimum and maximum rates.
8. THE Full_Page SHALL show everything in Requirements 1 and 3, the 60-second Rate_Stats (Requirement 8), the Network_Totals (Requirement 11), and the Connection and Deco_Unit (Requirement 12).
9. THE Full_Page MAY use the features of current browsers and SHALL NOT need a build step.
10. THE Compact_Page and the Full_Page SHALL use the same API response, so that using either causes no additional requests to the Deco_Mesh.

### Requirement 11: Network totals
**User Story:** As a home network owner, I want to see the total traffic and the number of devices online, so that I can judge the load on my network at a glance.
#### Acceptance Criteria
1. THE Backend SHALL include in the API response the number of Devices reported online by the Deco_Mesh, and the sums of their upload rates, download rates, and Bandwidth.
2. THE Backend SHALL calculate the Network_Totals from all reported Devices, not only the Top_Devices.
3. THE Backend SHALL exclude a Device from the Network_Totals and from Top_Devices if the Deco_Mesh reports it as not online.
4. THE Full_Page SHALL show the Network_Totals.

### Requirement 12: Connection details
**User Story:** As a home network owner, I want to see how each device is connected and to which Deco unit, so that I can tell weak Wi-Fi spots from busy devices.
#### Acceptance Criteria
1. THE Backend SHALL include the Connection for each Device in Top_Devices, or no value when the Deco_Mesh does not report it.
2. THE Backend SHALL determine the Deco_Unit of each Device by reading the client list of each Deco_Unit from the Deco_Mesh, and SHALL include the Deco_Unit nickname for each Device in Top_Devices, or no value when it is unknown.
3. THE Backend SHALL refresh the Device-to-Deco_Unit mapping at an interval set in Config, with a default of 60 seconds, and SHALL skip the refresh when the interval is set to 0.
4. THE Backend SHALL reuse the existing Deco_Mesh session for these reads and SHALL authenticate again at most once per read if the session has expired.
5. IF a refresh of the mapping fails, THEN THE Backend SHALL keep the last known mapping and SHALL NOT change the error state of the polling of Device rates, except that a rejection of the credentials SHALL stop polling as in Requirement 9.3.
6. THE Full_Page SHALL show the Connection and Deco_Unit for each Device, with a dash where a value is missing.

### Requirement 13: Demo data indicator
**User Story:** As a developer or owner running the dashboard against the mock Deco, I want the page to say the data is made up, so that I do not mistake it for my real network.
#### Acceptance Criteria
1. WHEN the Deco_Mesh that the Deco_Client talks to is the mock Deco_Mesh, THE Backend SHALL include `"demo": true` in the API response.
2. WHERE the Deco_Mesh is a real Deco_Mesh, THE Backend SHALL NOT include a `demo` field.
3. WHERE the API response says the data is demo data, THE Full_Page SHALL show a visible "Demo data" label.
4. THE Compact_Page SHALL NOT show the label.

### Requirement 14: Responsive full page
**User Story:** As a home network owner, I want the full page to fit my phone, so that I can read it without scrolling sideways.
#### Acceptance Criteria
1. WHERE the Full_Page is wider than 700 px, THE Full_Page SHALL show the table with all columns.
2. WHERE the Full_Page is 700 px wide or less, THE Full_Page SHALL show the Card_Layout instead of the table.
3. THE Card_Layout SHALL show for each Device, on the first line, the rank, name, and 60-second average Bandwidth, and on the second line the download rate, upload rate, Connection, and Deco_Unit, leaving out a Connection or Deco_Unit that is unknown.
4. WHEN a user taps or clicks a card, or activates its toggle button with the keyboard, THE Full_Page SHALL show the MAC address, current Bandwidth, and 60-second minimum and maximum Bandwidth for that Device, and SHALL hide them again on the next activation.
5. THE Full_Page SHALL keep a card open across automatic refreshes and changes of rank, for as long as the Device stays on the page.
6. THE Full_Page SHALL need no horizontal scrolling in the Card_Layout at widths of 320 px and above.
7. THE Full_Page header and Network_Totals SHALL wrap onto further lines instead of overflowing in the Card_Layout.
8. THE toggle button SHALL tell assistive technology whether its card is open.
9. THE Full_Page SHALL use the same API response in both layouts, so that changing the layout causes no additional requests.

### Requirement 15: Light and dark theme
**User Story:** As a home network owner, I want to choose a light or dark colour theme, so that the page suits my screen and my surroundings.
#### Acceptance Criteria
1. THE Full_Page SHALL provide a button that cycles the colour theme through Auto, Light and Dark.
2. WHILE the theme is Auto, THE Full_Page SHALL follow the light or dark setting of the browser or operating system, and SHALL follow it again if that setting changes.
3. WHEN the user changes the theme, THE Full_Page SHALL apply it at once, without reloading.
4. THE Full_Page SHALL remember the chosen theme in the browser and SHALL apply it before the first paint on later visits, so that the page does not flash the wrong colours.
5. IF the browser does not allow the choice to be stored, THEN THE Full_Page SHALL still work and SHALL use the Auto theme on the next visit.
6. THE theme button SHALL show the current theme and SHALL work with the keyboard.
7. THE Compact_Page SHALL NOT offer a theme button and SHALL keep its dark colours.
