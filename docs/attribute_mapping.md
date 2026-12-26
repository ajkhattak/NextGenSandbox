# Use Your Own Attribute File

`sandbox --conf` can read divide attributes from a parquet file with any column
names. A small YAML file, the mapping, tells Sandbox which column holds each
attribute.

You don't need this for the v2.2 hydrofabric or for files that `sandbox terrain`
writes from it.

## Steps

1. Put a copy of
   [`configs/divide_attributes/hydrofabric_2.2.yaml`](https://github.com/ajkhattak/NextGenSandbox/blob/main/configs/divide_attributes/hydrofabric_2.2.yaml)
   next to your configuration file, for example as `my_attributes.yaml`.

2. Write your column names in it. Remove the attributes your file does not have.

    ```yaml
    divide_id: catchment_id        # the column with the divide IDs

    columns:                       # Sandbox name: [your column, its unit, default]
      soil_b: [bexp_top, dimensionless, 16]
      soil_ksat: [ksat_top, m/s, 3.38e-06]
      elevation: [elev_mean, cm, 400]
      giuh: [giuh, min]
      # ... every attribute that your models use
    ```

3. Name both files in your configuration:

    ```yaml
    general:
      divide_attributes: "/path/to/my_attributes.parquet"
      divide_attributes_mapping: "my_attributes.yaml"
    ```

4. Check them, then generate the model configurations:

    ```bash
    sandbox validate -i sandbox_config.yaml
    ```

    ```bash
    sandbox --conf -i sandbox_config.yaml
    ```

## Rules

- **Attributes:** list every attribute your models use. They are in
  [Divide attributes the models use](configuration_reference.md#divide-attributes-the-models-use).
- **Units:** each unit must be the one in that table, written the same way.
  Sandbox does not convert units yet: with another unit it stops. Convert the
  values in your file first, for example elevation from m to cm, then write the
  new unit.
- **Default:** used where a value is empty. It may be left out; an empty value
  is then an error. `giuh`, `twi`, and `width_dist` cannot have one.
- **Columns:** a column that is not in your file is an error, even with a default.
- **Divide IDs:** they must match the `divide_id` of your geopackages, such as
  `cat-1234`.
- **Class numbers:** `soil_type` must be the STAS class, and vegetation types the
  USGS class. Sandbox cannot tell if a file uses another classification, such as
  MODIS.

`giuh`, `twi`, `width_dist`, and `vegetation_fractions` are text in this form, with
fractions that sum to 1:

```json
[{"v": 14, "frequency": 0.6}, {"v": 18, "frequency": 0.4}]
```

Without `divide_attributes`, the mapping applies to the `divide-attributes` layer
of each geopackage.

## Errors

`sandbox validate` and `sandbox --conf` list every problem in the mapping at once:

```text
the divide attribute mapping /project/configs/my_attributes.yaml has these problems:
    elevation: column elev_mean is in m, but Sandbox needs cm
    soil_porosity: is missing, needed by CFE
  Sandbox does not convert units yet. Convert the values in your file to the unit it needs,
  then write that unit in the mapping.
```
