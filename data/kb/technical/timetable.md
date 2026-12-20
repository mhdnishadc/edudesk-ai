---
title: Timetable Builder
category: technical
language: en
---
# Timetable Builder

The Timetable Builder creates class and teacher timetables from periods, subjects, teacher allocations and room constraints.

## Creating a timetable

1. Define the bell schedule (periods and breaks) under **Academics > Timetable > Bell schedule**.
2. Assign teachers to subjects and sections under **Teacher allocation**.
3. Click **Auto-generate**. The solver places periods while respecting teacher availability, maximum periods per day and room capacity.
4. Review conflicts, adjust manually by drag and drop, then **Publish**.

## Resetting the timetable

To start over, open **Academics > Timetable**, choose the term, and click **Reset timetable**. Reset removes all placed periods for that term but keeps the bell schedule and teacher allocations. A published timetable must be unpublished before it can be reset. Reset cannot be undone, so export the current timetable to PDF first if you may need it.

## Conflicts

A red badge means a conflict: a teacher in two places at once, a room double-booked, or a teacher exceeding the daily maximum. Click the badge to see the conflicting periods. Auto-generate fails with `ERR-TT-01` when the constraints cannot be satisfied (usually too few teachers for the required periods).

## Substitutions

When a teacher is absent, use **Timetable > Substitutions** to assign a free teacher. Substitutions do not change the published timetable and are visible to teachers in the staff app.
