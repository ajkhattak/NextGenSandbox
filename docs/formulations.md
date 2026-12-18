# Supported Formulations

Formulations may omit `T-ROUTE` because the workflow appends it automatically.
All other model components must match a registered formulation.
Formulations marked *not yet tested* are registered and accepted by the
workflow but have not completed the project's full formulation test sequence.
Configuration generation for every registered formulation is checked
automatically on each pull request; that check does not run the models (see
[testing.md](./testing.md)).

## CFE

CFE is the Conceptual Functional Equivalent model. NextGenSandbox uses the
`cfe-s` model instance with Schaake runoff partitioning by default. To use
another configured instance, such as `cfe-x` with Xinanjiang runoff
partitioning, configure `formulations.<name>.model_instances.CFE` in
`sandbox_config.yaml`.

Supported CFE formulations:

- `NOM, CFE, T-ROUTE`
- `PET, CFE, T-ROUTE`
- `NOM, PET, CFE, T-ROUTE`
- `NOM, CFE, SMP, SFT, T-ROUTE`
- `SNOW17, PET, CFE, T-ROUTE`

## TOPMODEL

- `NOM, TOPMODEL, T-ROUTE`
- `PET, TOPMODEL, T-ROUTE`
- `NOM, PET, TOPMODEL, T-ROUTE`
- `SNOW17, PET, TOPMODEL, T-ROUTE`

## CASAM

CASAM is an LGAR-based, catchment-scale rainfall-runoff model.

- `NOM, CASAM, T-ROUTE`
- `PET, CASAM, T-ROUTE`
- `SNOW17, PET, CASAM, T-ROUTE` *(not yet tested)*
- `NOM, CASAM, SMP, SFT, T-ROUTE` *(not yet tested)*

## SAC-SMA (`SACSMA`)

Use `SACSMA` as the formulation component name. `SAC-SMA` is the model's
display name and repository name.

- `PET, SACSMA, T-ROUTE`: Use where snow accumulation and melt can be
  neglected. SAC-SMA receives precipitation directly from the forcing data.
- `SNOW17, PET, SACSMA, T-ROUTE`: Use when snow accumulation and melt
  need to be modeled. SAC-SMA receives rain plus melt from Snow17.

## Machine-Learning Models

- `LSTM`
- `dHBV`

## Model Source Code

The following hydrologic and hydraulic modules are supported by
NextGenSandbox.

| Model or module | Source repository |
|---|---|
| NOM (Noah-OWP-Modular) | [NOAA-OWP/noah-owp-modular](https://github.com/NOAA-OWP/noah-owp-modular) |
| CFE | [NOAA-OWP/cfe](https://github.com/NOAA-OWP/cfe) |
| TOPMODEL | [NOAA-OWP/topmodel](https://github.com/NOAA-OWP/topmodel) |
| Snow-17 | [NOAA-OWP/snow17](https://github.com/NOAA-OWP/snow17) |
| PET (Potential Evapotranspiration) | [NOAA-OWP/evapotranspiration](https://github.com/NOAA-OWP/evapotranspiration) |
| SAC-SMA | [NOAA-OWP/sac-sma](https://github.com/NOAA-OWP/sac-sma) |
| CASAM (LGAR-based rainfall-runoff model) | [NOAA-OWP/LGAR-C](https://github.com/NOAA-OWP/LGAR-C) |
| LSTM (ML-based streamflow) | [NOAA-OWP/lstm](https://github.com/NOAA-OWP/lstm) |
| dHBV (ML-based streamflow) | [mhpi/dhbv2](https://github.com/mhpi/dhbv2) |
| SFT (SoilFreezeThaw) | [NOAA-OWP/soilfreezethaw](https://github.com/NOAA-OWP/soilfreezethaw) |
| SMP (SoilMoistureProfiles) | [NOAA-OWP/soilmoistureprofiles](https://github.com/NOAA-OWP/soilmoistureprofiles) |
| T-ROUTE (routing) | [NOAA-OWP/t-route](https://github.com/NOAA-OWP/t-route) |
