(function () {
  const map = L.map("map").setView([39.8283, -98.5795], 4);

  L.tileLayer("https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap contributors &copy; CARTO",
  }).addTo(map);

  const routeLayer = L.layerGroup().addTo(map);

  const form = document.getElementById("route-form");
  const startInput = document.getElementById("start-input");
  const finishInput = document.getElementById("finish-input");
  const submitBtn = document.getElementById("submit-btn");
  const statusBanner = document.getElementById("status-banner");
  const summarySection = document.getElementById("summary-section");
  const stopsSection = document.getElementById("stops-section");
  const stopsList = document.getElementById("stops-list");

  function showError(message) {
    statusBanner.textContent = message;
    statusBanner.classList.remove("hidden");
  }

  function clearError() {
    statusBanner.textContent = "";
    statusBanner.classList.add("hidden");
  }

  function renderRoute(data) {
    routeLayer.clearLayers();
    stopsList.innerHTML = "";

    const polyline = L.geoJSON(data.route.geometry, {
      style: { color: "#1d4ed8", weight: 4, opacity: 0.88 },
    }).addTo(routeLayer);

    L.circleMarker([data.start.latitude, data.start.longitude], {
      radius: 7,
      fillColor: "#15803d",
      color: "#ffffff",
      weight: 2,
      fillOpacity: 1,
    })
      .bindPopup(`<strong>Start</strong><br>${data.start.label}`)
      .addTo(routeLayer);

    L.circleMarker([data.finish.latitude, data.finish.longitude], {
      radius: 7,
      fillColor: "#b91c1c",
      color: "#ffffff",
      weight: 2,
      fillOpacity: 1,
    })
      .bindPopup(`<strong>Finish</strong><br>${data.finish.label}`)
      .addTo(routeLayer);

    data.fuel_stops.forEach((stop, idx) => {
      const marker = L.circleMarker([stop.latitude, stop.longitude], {
        radius: 7,
        fillColor: "#d97706",
        color: "#ffffff",
        weight: 2,
        fillOpacity: 1,
      })
        .bindPopup(
          `<strong>#${idx + 1} ${stop.name}</strong><br>` +
          `${stop.city}, ${stop.state}<br>` +
          `Price: $${stop.retail_price.toFixed(3)}/gal<br>` +
          `Fill: ${stop.gallons_to_fill.toFixed(2)} gal ($${stop.cost_usd.toFixed(2)})`
        )
        .addTo(routeLayer);

      const li = document.createElement("li");
      li.className = "stop-card";
      li.innerHTML = `
        <div class="stop-top">
          <span class="stop-name">${idx + 1}. ${stop.name}</span>
          <span class="stop-price mono">$${stop.retail_price.toFixed(3)}/gal</span>
        </div>
        <div class="stop-meta">${stop.city}, ${stop.state} &middot; Mile ${stop.mile_marker.toFixed(1)}</div>
        <div class="stop-fill mono">${stop.gallons_to_fill.toFixed(2)} gal &middot; $${stop.cost_usd.toFixed(2)}</div>
      `;
      li.addEventListener("click", () => {
        map.setView([stop.latitude, stop.longitude], Math.max(map.getZoom(), 9));
        marker.openPopup();
      });
      stopsList.appendChild(li);
    });

    document.getElementById("stat-distance").textContent = `${data.route.distance_miles.toLocaleString()} mi`;
    document.getElementById("stat-cost").textContent = `$${data.fuel_summary.total_fuel_cost_usd.toFixed(2)}`;
    document.getElementById("stat-gallons").textContent = `${data.fuel_summary.total_gallons.toFixed(1)} gal`;
    document.getElementById("stat-avg-price").textContent = `$${data.fuel_summary.average_price_per_gallon.toFixed(3)}`;
    document.getElementById("stops-count").textContent = String(data.fuel_summary.stops_count);

    summarySection.classList.remove("hidden");
    stopsSection.classList.remove("hidden");

    const bounds = polyline.getBounds();
    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [40, 40] });
    }
  }

  async function fetchAndRender(start, finish) {
    clearError();
    submitBtn.disabled = true;
    submitBtn.textContent = "Calculating...";

    try {
      const resp = await fetch("/api/route/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ start, finish }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        const msg = data.error || data.non_field_errors?.[0] || "Failed to calculate route.";
        showError(msg);
        return;
      }
      renderRoute(data);
    } catch (err) {
      showError("Network error while contacting routing API.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Plan Route";
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const start = startInput.value.trim();
    const finish = finishInput.value.trim();
    if (!start || !finish) return;

    const url = new URL(window.location.href);
    url.pathname = "/map/";
    url.searchParams.set("start", start);
    url.searchParams.set("finish", finish);
    window.history.replaceState({}, "", url);

    fetchAndRender(start, finish);
  });

  if (startInput.value.trim() && finishInput.value.trim()) {
    fetchAndRender(startInput.value.trim(), finishInput.value.trim());
  }
})();
