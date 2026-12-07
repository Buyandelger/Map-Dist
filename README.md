# Element Map

Run this desktop app with Python 3.10 or newer and Tkinter. The standard Windows Python installer includes Tkinter. Native Excel import has an optional dependency.

```powershell
py app.py
```

## Manage projects, dates, Points, Elements, and values

1. Under **Project**, click **New** and enter a name and description. Use the project dropdown to switch between datasets.
2. Select or add a date. Under **Points**, click **Add** and enter a name and coordinates as `latitude, longitude`. You can click the map to fill in the coordinates. The Points list shows the sites associated with the selected date.
3. Under **Elements**, click **Add** to name an Element at the selected Point. Then use **Edit** under **Values** to enter a reading for the selected date. If multiple readings exist for that date, the panel shows the most recently added one.

You can also double-click a row to edit it. Editing a Point lets you change its name and coordinates. Editing an Element lets you change its name. Deleting a Point also deletes its Elements and values. Deleting an Element also deletes its values. Deletions require confirmation.

## Import a spreadsheet

Select a project, click **Import spreadsheet**, and open a CSV or Excel `.xlsx` file. CSV works with the standard Python installation. To enable native Excel import, run `py -m pip install openpyxl` in the Python environment you use to launch the app. The importer reads the first worksheet and uses stored results for formula cells.

Use a header row with **Name**, **Latitude**, **Longitude**, **Date**, and one column per Element, such as **As** or **Cr**. You can use a combined **Coordinates** column for latitude and longitude. Both coordinates are required on every row with readings. Use `YYYY-MM-DD` in the **Date** column, or enter a shared date in the preview for rows without one. Blank measurement cells and fully blank rows are skipped.

Review the Point assignments in the preview. The app suggests an existing Point when the name and coordinates match. Each imported Point is linked to the dates on which it was sampled. Import skips readings with the same Point, Element, date, and value.

## Navigate the map

Scroll up over the map to zoom in toward the cursor, and scroll down to zoom out. You can also use **Zoom in** and **Zoom out**. Hold the left mouse button and drag to move the map. A click without dragging still picks coordinates or selects a Point. The bottom and right scrollbars also pan the map. Select **Reset map view** to see the whole world again.

**Terrain** is on by default. It shows shaded elevation and, as you zoom in, contour lines at 1,000 m, 500 m, and 250 m intervals. Closer views load a finer elevation grid and more detailed rivers and lakes. Waterways stay visible when you turn Terrain off.

**Detailed online contours** adds 100 m, 50 m, 25 m, and 10 m contour intervals as the visible area becomes smaller. It is enabled by default and downloads public elevation tiles for the visible map area in the background. The elevation service receives tile coordinates. The offline contours remain available if the connection fails or you turn off detailed contours. Contour interval is the vertical spacing between lines, and the displayed grid spacing describes the horizontal spacing used to generate them.

**Detailed online waterways** is enabled by default. Zoom in to see lakes, reservoirs, rivers, and streams mapped in OpenStreetMap. The app downloads vector tiles for the visible area in the background. The offline water layer covers broader views and serves as a fallback if the connection fails or you turn off the online layer. Coverage depends on what has been mapped. [OpenFreeMap](https://openfreemap.org/) · [OpenMapTiles](https://openmaptiles.org/docs/schema/) · [OpenStreetMap copyright](https://www.openstreetmap.org/copyright)

## Calculate averages across all dates

Open **Averages** and click **Calculate** to fill the table and generate IDW overlays for the project's Elements across all dates. Choose an Element from the dropdown to display its overlay. Hover over a map marker to see that Point's average. IDW requires at least two distinct locations.

## Calculate soil indices

Select a date, open one of the four soil-index tabs, and click **Calculate** to fill the table and generate its IDW overlays. Each tab uses the latest numeric reading for each Element at each Point on the selected date. The dropdown displays an existing overlay. **Clear** removes the tab's results and overlays.

The columns come from the project's Elements. **Reference values…** fills in workbook defaults where available. Enter references for additional Elements to calculate their results. Edits apply for the current session.

- **Бохирдлын зэрэг** uses `1 + concentration / MNS limit` for each Element.
- **Гео-хуримтлалын индекс** uses the workbook's `log₂(concentration / 1.5 × background)` formula.
- **Баяжилт/хуримтлалын индекс** divides the sample Element-to-Fe ratio by the background Element-to-Fe ratio. Enter **Sample Fe (%)** for each Element in **Reference values…**. Each Element uses its own Fe input across Points. The background Fe value remains a separate input.
- **Экологийн эрсдэл** multiplies each Element's concentration by its toxic factor.

Blank cells indicate missing reference values or insufficient readings.
The workbook has no CF-specific MNS limit or geo-accumulation background. To map saved CF readings directly, generate overlays in **Map controls** or **Averages**, then choose **CF**.

## Calculate a distribution

1. In **Map controls**, click **Draw IDW** to generate overlays for every date and Element with numeric readings at two or more distinct locations.
2. Choose a date and an Element to view a generated overlay. **Play dates** cycles through available overlays for the selected Element using a common color scale. **Clear IDW** hides the displayed overlay.
3. Switch tabs to view that tab's selected overlay, when available. Overlay selection preserves the current map view.

The calculation takes the latest numeric reading for the Element at each Point on the selected date, matches Element names without regard to case, and averages readings at identical coordinates. It uses IDW power 2 and a local distance approximation, so use Points in the same study area.

For Esri's [ArcGIS Spatial Analyst IDW tool](https://pro.arcgis.com/en/pro-app/latest/tool-reference/spatial-analyst/idw.htm), run the app from the project folder with ArcGIS Pro and an available Spatial Analyst license. The ArcGIS Python environment needs Tkinter.

```powershell
& 'C:\Program Files\ArcGIS\Pro\bin\Python\Scripts\propy.bat' app.py
```

If ArcPy or the Spatial Analyst license is unavailable, the app uses its local Python IDW engine. The map legend identifies which engine generated the result.

## Compare element distributions

Open **Duplication**, choose a project, and select one or more dates. Click **Calculate** to see one combined IDW image. Each element and date with numeric readings at two or more distinct coordinates contributes an equally weighted layer. Values are normalized within each layer. The combined score is higher where high values from multiple layers overlap, and areas outside all layer extents stay transparent. Use **Clear** to remove the image.

## Storage and map data

The app stores Projects, Dates, Points, Elements, and values in `elements.sqlite3`. The Windows installer version uses the local Element Map data folder. Existing records migrate to **Default project**, and the app uses existing readings to infer their Point-to-date assignments. Generated overlays stay available during the session until the project changes or its data is edited.

The offline basemap uses public-domain Natural Earth country boundaries, populated places, rivers, and lakes. [Natural Earth cultural data](https://www.naturalearthdata.com/downloads/50m-cultural-vectors/) · [Natural Earth physical data](https://www.naturalearthdata.com/downloads/50m-physical-vectors/)

The outline of Бөөнцагаан нуур (Böön Tsagaan Lake) is bundled separately and appears in the offline map as you zoom in. Shoreline data © OpenStreetMap contributors, available under the ODbL. [Lake shoreline](https://www.openstreetmap.org/relation/1667570) · [OpenStreetMap copyright](https://www.openstreetmap.org/copyright)

The shaded terrain and contours use the 10-arc-minute GMT Earth Relief grid at wide zoom levels and the 6-arc-minute grid at closer zoom levels, both based on Scripps SRTM15+ v2.7 (Tozer et al., 2019). This resolution is suitable for regional terrain rather than individual slopes or local terraces. The waterways switch from Natural Earth 1:50m to 1:10m at closer zoom levels. [GMT Earth Relief](https://www.generic-mapping-tools.org/remote-datasets/earth-relief.html) · [Natural Earth detailed waterways](https://www.naturalearthdata.com/downloads/10m-physical-vectors/)

Online contours use Mapzen Terrain Tiles hosted by AWS. Available elevation resolution varies by location. [AWS Open Data](https://registry.opendata.aws/terrain-tiles/) · [Mapzen source attribution](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)
