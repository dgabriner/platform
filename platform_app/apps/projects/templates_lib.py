"""Reusable project templates. Applying one creates a real project in the workspace."""

TEMPLATES = {
    "property-renovation": {
        "name": "Property renovation",
        "area": "Farm Land & Real Estate",
        "kind": "project",
        "budget": 45000.0,
        "contingency": 5000.0,
        "milestones": [
            ("Scope and permits", 14),
            ("Rough work", 45),
            ("Finish and punch list", 75),
        ],
        "tasks": [
            ("Walk the property and list defects", 0, 4.0, "Scope and permits"),
            ("Get three contractor quotes", 1, 3.0, "Scope and permits"),
            ("File permit packet", 2, 6.0, "Scope and permits"),
            ("Demolition and rough-in", 1, 24.0, "Rough work"),
            ("Inspect rough work", 2, 4.0, "Rough work"),
            ("Finish surfaces", 1, 20.0, "Finish and punch list"),
            ("Punch list and closeout", 2, 8.0, "Finish and punch list"),
        ],
        "costs": [
            ("Permit fees", "planned", "expense", 1200.0),
            ("Materials allowance", "planned", "material", 18000.0),
            ("Labor allowance", "planned", "labor", 22000.0),
        ],
    },
    "equipment-procurement": {
        "name": "Equipment procurement",
        "area": "Bakery",
        "kind": "project",
        "budget": 18000.0,
        "contingency": 1500.0,
        "milestones": [
            ("Need and spec", 7),
            ("Quotes and decision", 21),
            ("Delivery and install", 45),
        ],
        "tasks": [
            ("Write the equipment spec", 0, 2.0, "Need and spec"),
            ("Check power, water, and floor load", 1, 3.0, "Need and spec"),
            ("Collect three vendor quotes", 1, 4.0, "Quotes and decision"),
            ("Approve vendor and place order", 2, 2.0, "Quotes and decision"),
            ("Schedule delivery", 1, 1.0, "Delivery and install"),
            ("Install, train, and accept", 2, 6.0, "Delivery and install"),
        ],
        "costs": [
            ("Equipment", "planned", "purchase", 15000.0),
            ("Freight and install", "planned", "vendor", 2000.0),
        ],
    },
    "farm-infrastructure": {
        "name": "Farm infrastructure",
        "area": "Farm",
        "kind": "project",
        "budget": 22000.0,
        "contingency": 2500.0,
        "milestones": [
            ("Survey and design", 10),
            ("Materials on site", 25),
            ("Install and test", 40),
        ],
        "tasks": [
            ("Map water source and field layout", 0, 4.0, "Survey and design"),
            ("Size pump, pipe, and valves", 1, 3.0, "Survey and design"),
            ("Order pipe, fittings, and pump", 1, 2.0, "Materials on site"),
            ("Trench and lay main line", 1, 16.0, "Install and test"),
            ("Pressure test and flush", 2, 4.0, "Install and test"),
        ],
        "costs": [
            ("Pump and controls", "planned", "purchase", 4500.0),
            ("Pipe and fittings", "planned", "material", 8000.0),
            ("Trench labor", "planned", "labor", 6000.0),
        ],
    },
    "software-development": {
        "name": "Software development",
        "area": "Technology",
        "kind": "project",
        "budget": 0.0,
        "contingency": 0.0,
        "milestones": [
            ("Spec agreed", 5),
            ("First working slice", 14),
            ("Review and adopt", 21),
        ],
        "tasks": [
            ("Write the change spec and acceptance tests", 0, 3.0, "Spec agreed"),
            ("Implement the smallest useful slice", 1, 12.0, "First working slice"),
            ("Run make check and fix failures", 2, 3.0, "First working slice"),
            ("Review, adopt, and write a short retro", 1, 2.0, "Review and adopt"),
        ],
        "costs": [],
    },
    "grant-application": {
        "name": "Grant application",
        "area": "Consulting",
        "kind": "project",
        "budget": 500.0,
        "contingency": 100.0,
        "milestones": [
            ("Eligibility", 5),
            ("Draft", 18),
            ("Submit", 25),
        ],
        "tasks": [
            ("Confirm eligibility and deadline", 0, 2.0, "Eligibility"),
            ("Collect budget, letters, and maps", 1, 6.0, "Draft"),
            ("Write narrative and budget", 1, 10.0, "Draft"),
            ("Internal review", 2, 3.0, "Submit"),
            ("Submit and file the receipt", 2, 1.0, "Submit"),
        ],
        "costs": [
            ("Application copies and postage", "planned", "expense", 80.0),
        ],
    },
    "business-expansion": {
        "name": "Business expansion",
        "area": "SF/LV",
        "kind": "program",
        "budget": 30000.0,
        "contingency": 4000.0,
        "milestones": [
            ("Decision", 14),
            ("Setup", 45),
            ("Open", 70),
        ],
        "tasks": [
            ("Write the expansion goal and stop rules", 0, 3.0, "Decision"),
            ("Check cash, space, and staffing", 1, 6.0, "Decision"),
            ("Approve or decline the expansion", 2, 2.0, "Decision"),
            ("Permits, equipment, and hiring", 1, 20.0, "Setup"),
            ("Soft open and first-week review", 1, 8.0, "Open"),
        ],
        "costs": [
            ("Setup cash", "planned", "expense", 25000.0),
        ],
    },
    "recurring-operations": {
        "name": "Recurring operational work",
        "area": "Personal",
        "kind": "project",
        "budget": 0.0,
        "contingency": 0.0,
        "milestones": [
            ("This week", 7),
        ],
        "tasks": [
            ("Weekly review", 0, 1.0, "This week"),
            ("Payables and receipts", 1, 1.0, "This week"),
            ("Site or shop walkthrough", 1, 1.0, "This week"),
        ],
        "costs": [],
        "recurrence": "weekly",
    },
}


def template_choices():
    return [(slug, spec["name"]) for slug, spec in TEMPLATES.items()]
