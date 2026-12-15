# Client Pipeline CRM

A web app that tracks investment-office clients from first
contact to completed deal. Built with Flask and MySQL.

## Why I built it
An investment office was running its deals on Excel, which had
no alerts, no history and no clear workflow. I turned the
owner's requirements into a flowchart he approved, then built
this system from it.

## Status
Prototype. The office later adopted a different solution, so
this is not in production. It is a working build of the full
workflow.

## Features
- Pipeline stages: Potential, Active, Completed, Lapsed/Rejected
- Accept/Reject buttons that move a client between stages
- Leads that don't convert lapse automatically after 3 months
- Colour-coded deadline alerts on active deals
- Detail page per client with meeting summary
- Login with hashed passwords, CSRF protection, POST-only
  state changes and login rate limiting

## Tech
Python, Flask, MySQL, HTML/CSS

## Database
Tables: client, deal, investor, deal_investor, refund, users

## Run it locally
1. Clone the repo and create a virtual environment
2. pip install -r requirements.txt
3. Copy .env.example to .env and fill in your own values
4. Create the MySQL database [name] and run [schema file]
5. python app.py

## What I would improve
- Add automated tests
- Finish the investor module
- Add backups and HTTPS for deployment

