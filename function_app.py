import azure.functions as func
import json
from cat_dog_data_scrapper import run_scraper

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)

@app.function_name(name="animal_vaccination")
@app.route(route="animal_vaccination", methods=["GET"])
def animal_vaccination(req: func.HttpRequest) -> func.HttpResponse:
    species = req.params.get("species", "DOG").upper()

    try:
        data = run_scraper(species)
        return func.HttpResponse(
            json.dumps(data, indent=2),
            mimetype="application/json",
            status_code=200
        )
    except Exception as e:
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            status_code=500
        )
