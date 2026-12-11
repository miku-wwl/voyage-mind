import { useEffect, useRef } from 'react'
import {
  LngLatBounds,
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  Popup,
  setWorkerUrl,
} from 'maplibre-gl'
import maplibreWorkerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import 'maplibre-gl/dist/maplibre-gl.css'
import type { Itinerary } from './api'

setWorkerUrl(maplibreWorkerUrl)

export default function ItineraryMap({
  itinerary,
  selectedDay,
  dark,
  onSelectDay,
}: {
  itinerary: Itinerary
  selectedDay: number | null
  dark: boolean
  onSelectDay: (day: number | null) => void
}) {
  const hasRoutedGeometry = itinerary.geojson.features.some(
    (feature) =>
      feature.geometry.type === 'LineString' &&
      feature.properties?.route_type === 'REAL_ROUTED_GEOMETRY'
  )
  const container = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const selectDayRef = useRef(onSelectDay)
  const selectedDayRef = useRef(selectedDay)

  useEffect(() => {
    selectDayRef.current = onSelectDay
    selectedDayRef.current = selectedDay
  }, [onSelectDay, selectedDay])

  useEffect(() => {
    if (!container.current) return
    const points = itinerary.geojson.features.filter(
      (feature) => feature.geometry.type === 'Point'
    )
    const first = points[0]?.geometry.coordinates as number[] | undefined
    const map = new MapLibreMap({
      container: container.current,
      style: {
        version: 8,
        sources: {},
        layers: [
          {
            id: 'background',
            type: 'background',
            paint: { 'background-color': dark ? '#101a20' : '#e8eef0' },
          },
        ],
      },
      center: first ? [first[0], first[1]] : [172.6, -41.2],
      zoom: first ? 5 : 4,
      attributionControl: false,
    })
    mapRef.current = map
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    map.on('load', () => {
      map.addSource('itinerary', {
        type: 'geojson',
        data: itinerary.geojson as never,
      })
      map.addLayer({
        id: 'illustrative-route',
        type: 'line',
        source: 'itinerary',
        filter: [
          'all',
          ['==', ['geometry-type'], 'LineString'],
          [
            'any',
            ['!', ['has', 'route_type']],
            ['==', ['get', 'route_type'], 'STRAIGHT_LINE_ILLUSTRATION'],
          ],
        ],
        paint: {
          'line-color': '#0f766e',
          'line-width': 4,
          'line-dasharray': [1.5, 1.5],
          'line-opacity': 0.85,
        },
      })
      map.addLayer({
        id: 'routed-road',
        type: 'line',
        source: 'itinerary',
        filter: [
          'all',
          ['==', ['geometry-type'], 'LineString'],
          ['==', ['get', 'route_type'], 'REAL_ROUTED_GEOMETRY'],
        ],
        paint: {
          'line-color': '#0f766e',
          'line-width': 4,
          'line-opacity': 0.9,
        },
      })
      map.addLayer({
        id: 'city-points',
        type: 'circle',
        source: 'itinerary',
        filter: ['==', ['geometry-type'], 'Point'],
        paint: {
          'circle-radius': 8,
          'circle-color': [
            'case',
            ['==', ['get', 'role'], 'origin'],
            '#2563eb',
            '#0f766e',
          ],
          'circle-stroke-color': '#ffffff',
          'circle-stroke-width': 2,
        },
      })
      if (selectedDayRef.current !== null)
        map.setFilter('city-points', [
          'all',
          ['==', ['geometry-type'], 'Point'],
          [
            'any',
            ['!', ['has', 'day']],
            ['==', ['get', 'day'], selectedDayRef.current],
          ],
        ])
      for (const feature of points) {
        const coordinates = feature.geometry.coordinates as number[]
        const city = String(feature.properties?.city ?? 'Reference point')
        const day =
          typeof feature.properties?.day === 'number'
            ? feature.properties.day
            : null
        const role = String(feature.properties?.role ?? 'stop')
        const popup = new Popup({ offset: 18 }).setText(
          role === 'origin'
            ? `Origin · ${city}`
            : day
              ? `Day ${day} · ${city}`
              : city
        )
        const marker = new Marker({
          color: role === 'origin' ? '#2563eb' : '#0f766e',
        })
          .setLngLat([coordinates[0], coordinates[1]])
          .setPopup(popup)
          .addTo(map)
        if (day !== null) {
          const element = marker.getElement()
          element.title = `Select Day ${day} · ${city}`
          element.setAttribute('aria-label', `Select Day ${day} · ${city}`)
          element.addEventListener('click', () => selectDayRef.current(day))
        }
      }
      const coords = points.map(
        (feature) => feature.geometry.coordinates as number[]
      )
      if (coords.length > 1) {
        const bounds = coords.reduce(
          (value, point) =>
            value.extend([point[0], point[1]] as [number, number]),
          new LngLatBounds(
            [coords[0][0], coords[0][1]],
            [coords[0][0], coords[0][1]]
          )
        )
        map.fitBounds(bounds, { padding: 70, maxZoom: 7, duration: 0 })
      }
    })
    return () => {
      mapRef.current = null
      map.remove()
    }
  }, [itinerary, dark])

  useEffect(() => {
    const map = mapRef.current
    if (!map?.isStyleLoaded() || !map.getLayer('city-points')) return
    map.setFilter(
      'city-points',
      selectedDay === null
        ? ['==', ['geometry-type'], 'Point']
        : [
            'all',
            ['==', ['geometry-type'], 'Point'],
            ['any', ['!', ['has', 'day']], ['==', ['get', 'day'], selectedDay]],
          ]
    )
  }, [selectedDay])

  return (
    <div className='overflow-hidden rounded-xl border'>
      <div
        ref={container}
        className='h-[340px] w-full'
        aria-label='Offline itinerary map'
      />
      <div className='flex flex-wrap items-center justify-between gap-2 border-t bg-card px-4 py-3 text-xs text-muted-foreground'>
        <span>
          {hasRoutedGeometry
            ? 'Solid line: selected OSRM road geometry from OpenStreetMap (ODbL); excludes live traffic and navigation guarantees. Dashed lines are illustrations.'
            : 'Offline reference map. Dashed route lines are straight-line illustrations, not roads or navigation.'}
        </span>
        <button
          className='font-medium text-primary underline underline-offset-2'
          onClick={() => {
            selectDayRef.current(null)
            mapRef.current?.fitBounds(mapRef.current.getBounds(), {
              padding: 50,
              maxZoom: 5,
            })
          }}
        >
          Show all stops
        </button>
      </div>
    </div>
  )
}
