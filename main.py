import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

# Create the FastAPI app instance
app = FastAPI(
    title="Carbon Avoidance Calculator API",
    description="An API that uses NASA POWER project data to estimate the potential CO2 emissions avoided by using solar panels.",
)

# --- Pydantic Models for structured, validated responses ---
class CalculationResult(BaseModel):
    solar_insolation_kwh_per_m2_per_day: float = Field(..., description="Average solar energy received from NASA POWER data.")
    potential_energy_kwh_per_day: float = Field(..., description="Potential electricity generated per square meter of solar panel.")
    co2_avoided_grams_per_day: float = Field(..., description="Potential CO2 emissions avoided per day per square meter.")

class APIResponse(BaseModel):
    request_latitude: float
    request_longitude: float
    calculation_inputs: dict
    potential_carbon_avoidance: CalculationResult

# --- Core Algorithm Logic in the API Endpoint ---

@app.get("/calculate_carbon_avoidance", response_model=APIResponse)
async def get_carbon_avoidance(
    lat: float = Query(..., ge=-90, le=90, description="Latitude of the location."),
    lon: float = Query(..., ge=-180, le=180, description="Longitude of the location."),
    panel_efficiency: float = Query(0.20, gt=0, le=1, description="Efficiency of the solar panel (e.g., 0.20 for 20%)."),
    carbon_intensity: float = Query(400.0, ge=0, description="Grams of CO2 emitted per kWh from the local power grid.")
):
    """
    Calculates the potential carbon footprint avoidance for a given location using solar panels.
    """
    power_api_url = (
        'https://power.larc.nasa.gov/api/temporal/daily/point'
        f'?parameters=ALLSKY_SFC_SW_DWN'
        '&community=RE'
        f'&longitude={lon}'
        f'&latitude={lat}'
        '&start=20230101&end=20230101' # Fetch a representative day
        '&format=JSON'
    )

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(power_api_url, timeout=15.0)
            # Raise an exception for bad status codes (4xx or 5xx)
            response.raise_for_status()
            nasa_data = response.json()

        # --- Data Extraction and Calculation ---
        # Use .get() for safer dictionary access
        parameter = nasa_data.get("properties", {}).get("parameter", {})
        solar_insolation_data = parameter.get("ALLSKY_SFC_SW_DWN")

        if not solar_insolation_data:
            raise HTTPException(status_code=404, detail="Solar insolation data not found for this location in the NASA POWER response.")

        # Get the first value from the dictionary of solar data
        solar_insolation_kwh = next(iter(solar_insolation_data.values()), -1.0)
        
        if solar_insolation_kwh < 0: # NASA uses -999 for missing data
             raise HTTPException(status_code=404, detail="NASA POWER has no data for the requested point (it may be over a deep ocean).")

        # 1. Potential electricity generated per square meter of solar panel
        potential_energy_kwh = solar_insolation_kwh * panel_efficiency

        # 2. CO2 emissions avoided
        co2_avoided_grams = potential_energy_kwh * carbon_intensity
        
        # --- Format and return the final JSON response ---
        return {
            "request_latitude": lat,
            "request_longitude": lon,
            "calculation_inputs": {
                "panel_efficiency_used": panel_efficiency,
                "grid_carbon_intensity_gCO2_per_kWh": carbon_intensity,
            },
            "potential_carbon_avoidance": {
                "solar_insolation_kwh_per_m2_per_day": solar_insolation_kwh,
                "potential_energy_kwh_per_day": potential_energy_kwh,
                "co2_avoided_grams_per_day": co2_avoided_grams,
            }
        }

    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Request to NASA POWER API timed out.")
    except httpx.RequestError:
        raise HTTPException(status_code=502, detail="A network error occurred while trying to connect to the NASA POWER API.")
    except (KeyError, TypeError, IndexError) as e:
         raise HTTPException(
            status_code=500, 
            detail=f"Failed to parse the data from NASA POWER API. Error: {e}"
        )