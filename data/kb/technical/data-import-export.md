---
title: Bulk Import and Data Export
category: technical
language: en
---
# Bulk Import and Data Export

## Importing students

Use **Students > Import** to upload a CSV based on the provided template. Required columns are admission number, first name, last name, grade, section, date of birth and a parent mobile number. Dates must be in `YYYY-MM-DD` format.

Common import errors:

- `ERR-IMP-01`: a required column is missing or renamed. Download the latest template.
- `ERR-IMP-02`: duplicate admission number, either within the file or already in EduDesk.
- `ERR-IMP-03`: invalid date format.
- `ERR-IMP-04`: the grade or section does not exist yet. Create it under **Academics > Classes** first.

The import runs as a background job; you get an email with a row-level error report when it finishes.

## Exporting data

Any list (students, staff, fees, attendance) can be exported to Excel or CSV with the **Export** button. A full data export of the school, for migration or backup, is available to the school owner account under **Settings > Data > Full export** and is emailed as a download link valid for 24 hours.
