# Dental OS 0.243: appointments from a hospital's FHIR export

A FHIR R4 bulk export can now bring the old system's appointments across, so people booked before the move keep their bookings.

## What it adds

- `Appointment` resources are read into the appointments the Move in page already brings in from a CSV or Open Dental file, and go through the same steps there.
- The person is the Patient participant. The clinician is the first Practitioner, matched to the staff brought in from the same export. The chair or room is the first Location, by name: a chair here with that name is used, otherwise the usual stand-in chair.
- The length is `minutesDuration`, otherwise the minutes from start to end.
- Times come in at the clinic's own time. A FHIR start carries its offset (for example Z or +01:00), and it is turned into the clinic's time zone, so a clinic in Lagos sees 09:30Z as 10:30.
- The status comes from FHIR's AppointmentStatus: booked, arrived and checked in become booked here; fulfilled becomes done; no-show becomes missed; waitlist goes on the ASAP list; proposed and pending come in with no time, to be booked. Cancelled and entered in error are left out and counted. Any other status, a start time that cannot be read and a person not in the export are listed as problems.
- The description, else the first service type or the appointment type, becomes the appointment's note.
- The demo pack now has Akosua Demo-Mensah's booked follow-up and one cancelled appointment, and the demo script shows the booking.

Source: the AppointmentStatus value set, hl7.org/fhir/R4/valueset-appointmentstatus.html, read 26 December 2026. The Appointment page itself (hl7.org/fhir/R4/appointment.html) could not be read from here that day, so the use of start, end, minutesDuration, participant.actor, serviceType, appointmentType and description follows the R4 resource as it is generally known and is not checked against that page.

## Tests

`tests.test_v243` (4 tests), and `tests.test_v239` for the demo pack's appointments. What was run: see the pull request.
