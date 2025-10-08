import httpx
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware

# Create the FastAPI app instance
app = FastAPI(
    title="Carbon Avoidance Calculator API",
    description="An API that uses NASA POWER project data to estimate the potential CO2 emissions avoided by using solar panels.",
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Frontend origin
    allow_credentials=True,
    allow_methods=["*"],  # GET, POST, PUT, DELETE etc.
    allow_headers=["*"],  # Allow any headers
)


# Pydantic Models
class CalculationResult(BaseModel):
    solar_insolation_kwh_per_m2_per_day: float = Field(..., description="Average solar energy received from NASA POWER data.")
    potential_energy_kwh_per_day: float = Field(..., description="Potential electricity generated per square meter of solar panel.")
    co2_avoided_grams_per_day: float = Field(..., description="Potential CO2 emissions avoided per day per square meter.")

class APIResponse(BaseModel):
    request_latitude: float
    request_longitude: float
    adjusted_latitude: float
    adjusted_longitude: float
    calculation_inputs: dict
    potential_carbon_avoidance: CalculationResult

# function
def adjust_coordinates(lat: float, lon: float):
    # Reflect latitude if beyond poles
    while lat > 90 or lat < -90:
        if lat > 90:
            lat = 180 - lat
        elif lat < -90:
            lat = -180 - lat

    # Wrap longitude to [-180, 180]
    lon = ((lon + 180) % 360) - 180

    return lat, lon

# Algorithm
@app.get("/calculate_carbon_avoidance", response_model=APIResponse)
async def get_carbon_avoidance(
    lat: float = Query(..., description="Latitude of the location."),
    lon: float = Query(..., description="Longitude of the location."),
    panel_efficiency: float = Query(0.20, gt=0, le=1, description="Efficiency of the solar panel."),
    carbon_intensity: float = Query(400.0, ge=0, description="Grams of CO2 emitted per kWh from the local power grid.")
):
    """
    Calculates potential CO2 emissions avoided by using solar panels.
    User-provided lat/lon are automatically adjusted to valid Earth ranges.
    """

    # Adjust coordinates
    lat_adj, lon_adj = adjust_coordinates(lat, lon)

    power_api_url = (
        'https://power.larc.nasa.gov/api/temporal/daily/point'
        f'?parameters=ALLSKY_SFC_SW_DWN'
        '&community=RE'
        f'&longitude={lon_adj}'
        f'&latitude={lat_adj}'
        '&start=20230101&end=20230101'
        '&format=JSON'
    )

    try:
        async with httpx.AsyncClient() as client:
            response = await client.get(power_api_url, timeout=15.0)
            response.raise_for_status()
            nasa_data = response.json()

        parameter = nasa_data.get("properties", {}).get("parameter", {})
        solar_insolation_data = parameter.get("ALLSKY_SFC_SW_DWN")

        if not solar_insolation_data:
            raise HTTPException(
                status_code=404,
                detail="NASA POWER has no data for the requested location."
            )

        solar_insolation_kwh = next(iter(solar_insolation_data.values()), -1.0)
        if solar_insolation_kwh < 0:
            raise HTTPException(
                status_code=404,
                detail="NASA POWER has no data for the requested point."
            )

        potential_energy_kwh = solar_insolation_kwh * panel_efficiency
        co2_avoided_grams = potential_energy_kwh * carbon_intensity

        return {
            "request_latitude": lat,
            "request_longitude": lon,
            "adjusted_latitude": lat_adj,
            "adjusted_longitude": lon_adj,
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
        raise HTTPException(status_code=502, detail="A network error occurred while connecting to NASA POWER API.")
    except (KeyError, TypeError, IndexError) as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to parse NASA POWER data. Error: {e}"
        )