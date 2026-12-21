# Changelog

## 0.1.3

**After updating:** nothing to do. The broker restarts, and everything connects again by itself.

- **Other apps keep finding the broker:** they ask Home Assistant for the broker's address and login, which this app registered only when it started. When that registration disappeared, apps that were connected stayed connected, but an app that restarted, for example for an update, couldn't connect any more until this app was restarted. It now checks every minute, puts a missing registration back and says so in the log.
- **Another broker:** if other apps are sent to another MQTT broker app, the log names it.

## 0.1.2

**After updating:** nothing to do.

- **No double slash in the log:** the broker logged `Saving in-memory database to /data//mosquitto.db`. It is now `/data/mosquitto.db`; the file is the same one.

## 0.1.1

**After updating:** nothing to do.

- **Known topics under the Traffic filter:** click the filter for the topics the broker has seen, one level at a time: a branch as `goodwe/#` with its number of topics, a topic as itself. Choosing a branch lists what is under it; typing narrows the list. Arrow keys and Enter work too, Escape closes the list.

## 0.1.0

- First version: the Mosquitto 2.1.4 broker with go-auth logins (Home Assistant users, local logins and the system users), discovery to Home Assistant and the `mqtt` service for other apps, as the Mosquitto app; and a dashboard with the clients, topics, live traffic, Home Assistant discovery, statistics and the log, publishing and clearing retained messages, and switching Home Assistant over from another broker.
