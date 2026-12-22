# Report export

R-1. On the page "Reports" a user selects a period and presses "Export".
R-2. The formats are CSV and XLSX; the default is CSV.
R-3. The period is at most 366 days; a longer period shows "Choose a period up to one year" and nothing is exported.
R-4. A report with up to 10 000 rows is downloaded at once; a larger one is prepared in the background and the link arrives by email.
R-5. The CSV file uses UTF-8, the separator ";" and the header row.
R-6. Only users with the role "Analyst" or "Admin" see the button "Export".
R-7. An export with no rows downloads a file with the header row only.
