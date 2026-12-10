# Inventur

Inventur-Ansicht: *Inventarisieren* (Hauptmenü, nur bei aktiver Inventur)

## Screenshots

```{toggle}

### Raum Übersicht

![Inventorize rooms](/_static/inventorize-rooms.webp){w=400px}

### Raum inventarisieren

![Inventorize room](/_static/inventorize-room.webp){w=400px}

```

## Inventur Prozess

### Voraussetzungen

- Berechtigung *Inventarisieren* (siehe [Gruppen und Berechtigungen](berechtigungen.md#gruppen-und-berechtigungen))
- Endgerät (Smartphone, Tablet, Notebook) mit aktuellem Mozilla Firefox oder Google Chrome Browser
- Aktuelle Inventur (*Datenhaltung > Inventuren*, *Aktiv*) angelegt

### Vorgehen

- Inventur-Modus aufrufen: [Inventarisieren](/inventory/){.external}
- Raum auswählen
- Geräteliste abarbeiten

  Via Button `State` können die drei Status eines Devices durchgewechselt und aktiviert werden:

    - ![Button Unknown](/_static/inventorize-status-btn-unknown.webp){w=30px}: Status unklar/aktuell nicht bearbeitet/hat keinen aktuellen Inventurstempel
    - ![Button Found](/_static/inventorize-status-btn-found.webp){w=30px}: Device gefunden/ist in diesem Raum
    - ![Button Not Found](/_static/inventorize-status-btn-notfound.webp){w=30px}: Device ist nicht in diesem Raum

- Gerät ist aktuell verliehen: siehe [Hinweise Verleihgeräte](#verleihgeräte)
- Gerät in Raum gefunden, welches nicht in der Liste ist: via "Add device" hinzufügen und Status setzen
- Es können [Inventurnotizen](#notizen) zu jedem Gerät und/oder zu jedem Raum angegeben werden
- Rauminventur speichern
- Das wars, nächster Raum

### Notizen

Für Geräte wie auch für Räume können Inventurnotizen <img alt="Note icon" src="../_static/fa-comment-alt.svg" class="fa-svg inline" /> angelegt werden. Das Icon <img alt="Note icon" src="../_static/fa-comment-alt-solid.svg" class="fa-svg inline" /> signalisiert eine vorhandene Inventurnotiz.

Geräte-Inventurnotizen erscheinen auch im [SAP-Abgleich](#sap-abgleich).

### Sonderfälle

#### Nicht auffindbare Geräte

Wird ein Gerät über den Inventurmodus auf "Nicht auffindbar" gesetzt, muss das entsprechende Gerät auch wieder über den Inventurmodus auf "Gefunden" gesetzt werden, damit der aktuelle Inventurstempel auf den neuen Status zeigt.  
Wird ein Gerät mit dem Status "Nicht auffindbar" über sonstige Mechanismen der DLCDB (Backend, Django-Admin etc.) wieder einem neuen Raum zugeordnet, bleibt der Inventurstempel auf dem letzten inventarisierten Record "Nicht auffindbar".

#### Verleihgeräte

- Wird bei einem verliehenen Gerät auf "Ist nicht da" geklickt, wird das verliehen Gerät automatisch in den Raum "Extern" verschoben, der Verleih bleibt jedoch bestehen. Erst im Raum "Extern" (Hint: Raumverwaltung > Raum: `is_external`) wird beim Klick auf "Ist nicht da" der Verleih abgebrochen und der Status "Nicht auffindbar" gesetzt.
- Wird ein aktuell verliehenes Gerät in einem Raum gefunden und auf "Ist da" geklickt, wird die Raumzuordnung des Verleihs geändert, der Verleih bleibt jedoch weiterhin bestehen.
- Die Existenz von Geräten, die aktuell verliehen sind müssen vom Leihenden bestätigt werden. Das *management command* `verify_lendings --help` kann das Anmailen der Leihenden übernehmen.
- Die Rückmeldung des Leihenden muss als Inventur-Notiz beim Gerät eingetragen werden, z.B. "Besitz bestätigt durch Ausleiher\*in via Email vom YYYY-MM-DD".
- Es muss sichergestellt sein, dass für jeden Verleih auch eine Unterschrift des Leihenden geleistet wurde. Die Verleihzettel sind daher ebenfalls auf Vollständigkeit zu kontrollieren.
- Beim Abschluss der Inventur kann das Formblatt "Liste im Besitz von Mitarbeitern befindlicher Sachanlagen" über die Navigation der Inventur-App (Eintrag *VG bei MAs* in der zweiten Navigationszeile) generiert werden.

### Nacharbeiten

- [SAP-Abgleich (*Einstellungen › SAP-Abgleich*)](#sap-abgleich)

## Geräte-Übersicht

Zu Recherchezwecken und zur manuellen Raumzuordnung - ohne Inventur-Record - existiert eine *Devices*-Übersicht in der Navigation der Inventur-App (*Devices*; nicht zu verwechseln mit der allgemeinen Geräte-Übersicht *Hauptmenü › Geräte*). Diese Übersicht zeigt die Devices der eigenen [Mandanten](berechtigungen.md#mandanten); ist bei der Inventur *Geräte-Suche ist Tenant-spezifisch* ausgeschaltet, zeigt sie alle Devices.

Die Übersicht ist durchsuch- und filterbar (z.B. nach Geräteklasse, Inventurstatus ausstehend etc.).

![Inventorize devices overview](/_static/inventorize-devices.webp){w=400px}

## Hinweise

- Änderungen im Inventurmodus werden erst mit dem Button "Save inventory for room..." übertragen; bis dahin lässt sich der Status beliebig ändern.
- Die angemeldete Person wird in Auswertungen vermerkt. Deshalb personalisierte Accounts nutzen (z.B. nicht 'admin').
- Ein Raum gilt als fertig inventarisiert, wenn alle Devices die aktuell diesem Raum zugeordnet sind irgendeinen Record vom Typ INROOM oder LENT haben, der einen aktuellen Inventurstempel hat.

## SAP-Abgleich

### Eingabe-/Ausgabedateien

- Importdateien

  Importdateien, welche aus dem SAP-System erzeugt wurden, werden vor dem Import folgendermaßen aufbereitet:

    - überflüssige Zeilen am Dateibeginn werden entfernt, die Datei muss mit den Spaltenköpfen beginnen
    - die Spaltenköpfe dürfen keine "Dubletten" enthalten. Beispielsweise kann der Spaltenkopf "Anlagenbezeichnung" mehrfach vorkommen. Ein zweites Vorkommen ist dann umzubenennen oder zu löschen
    - die Datei muss UTF-8 kodiert sein
    - Hint: SAP-Abzug mit LibreOffice Calc öffnen und als CSV-Datei abspeichern

- Ausgabedateien

  Als Ausgabedatei eines "Abgleichs" produziert die DLCDB ein CSV-Format, welches direkt mit Excel geöffnet werden kann. Die Ausgabedatei ist das Ergebnis der Inventur und enthält unverändert die Spalten der Importdatei, erweitert um neue Spalten mit Inventur-relevanten Daten.

- Was geschieht beim SAP-Abgleich?
    - Die Inventurliste der Verwaltung wird Zeile für Zeile durchgegangen
    - Für jede Zeile wird ein Query auf die SAP-Nummer in der DLCDB gemacht
    - Wird das Objekt in der DLCDB nicht gefunden, wird in die neue SPALTE STATUS ein "NICHT IN DLCDB" angehängt
    - Wird ein Objekt gefunden, wird dies ebenfalls mit weiteren Metadaten (wann, von wem, Notiz) angehängt.

## QR-Code-basierte Inventur

(section-qr-user-story)=

Die Inventur kann über einen eingebauten QR-Code-Scanner erfolgen:

- Tip: Mobiles Endgerät (Smartphone, Tablet) nutzen
- Inventur-Ansicht öffnen
- *QR-Scanner* (Schalter rechts oben) einschalten — die Seite lädt automatisch neu
- Raum-Schild scannen, App wechselt in den gescannten Raum
- Assets scannen
- Nächstes Raum-Schild scannen
- Assets scannen
- Werden in einem Raum QR-Codes von Assets gescannt, die bisher nicht diesem Raum zugeordnet wurden, werden sie dem Raum zugeordnet.

### Bedingungen

- Smartphone/Scanner muss Zugriff auf die DLCDB haben
- Devices sind mit QR-Codes versehen, die einen bestimmten Inhalt codieren (siehe unten).

### QR-Codes

- Jedes Device und jeder Raum hat automatisch eine eindeutige UUID
- Der QR-Code eines Devices oder Raums setzt sich aus Prefix, Infix und UUID zusammen, z.B. `DLCDBD3f2c…`:

    - Prefix: `QRCODE_PREFIX` in den Settings (`DLCDB`), unterscheidet eigene von fremden QR-Codes. Fremde QR-Codes ignoriert der Scanner.
    - Infix: `QRCODE_INFIXES` in den Settings, `D` für Devices, `R` für Räume
    - UUID des Devices bzw. Raums

- Etiketten drucken: Raum öffnen › Karte *QR-Code* › *QR codes of the room and its devices* (Raum-Code und die Codes seiner Geräte)

:::{warning}
Prefix und Infixe im laufenden Betrieb nicht ändern: Bereits gedruckte QR-Codes erkennt der Scanner sonst nicht mehr.
:::
