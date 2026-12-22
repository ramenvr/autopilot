import { createScene, panel, fpsMeter } from 'aura-kit';

const app = document.getElementById('app');
const countStrong = document.querySelector('#petal-count strong');

const { THREE, scene, camera, controls, onFrame } = createScene({
  container: app,
  background: '#09101a',
  camera: 'perspective',
  controls: 'orbit',
  lights: true,
});

scene.fog = new THREE.Fog('#09101a', 13, 34);
camera.position.set(0, 4.2, 15.5);
controls.target.set(0, 1.1, 0);
controls.minDistance = 7;
controls.maxDistance = 28;
controls.update();

const hemisphere = new THREE.HemisphereLight('#dbeaff', '#253040', 1.55);
scene.add(hemisphere);
const warmLight = new THREE.DirectionalLight('#ffd9a6', 3.8);
warmLight.position.set(-5, 10, 7);
scene.add(warmLight);
const coolFill = new THREE.DirectionalLight('#8db8ff', 1.7);
coolFill.position.set(8, 4, -10);
scene.add(coolFill);

const ground = new THREE.Mesh(
  new THREE.CircleGeometry(25, 64),
  new THREE.MeshStandardMaterial({ color: '#0b1620', roughness: 1, metalness: 0 })
);
ground.rotation.x = -Math.PI / 2;
ground.position.y = -4.2;
scene.add(ground);

const controlsPanel = panel([
  { key: 'clusterCount', label: 'Cluster count', type: 'range', default: 12, min: 1, max: 24, step: 1 },
  { key: 'clusterRadius', label: 'Cluster radius', type: 'range', default: 2.8, min: 0.5, max: 5, step: 0.1 },
  { key: 'petalsPerCluster', label: 'Petals / cluster', type: 'range', default: 400, min: 50, max: 700, step: 10 },
  { key: 'petalScale', label: 'Petal scale', type: 'range', default: 0.34, min: 0.08, max: 0.75, step: 0.01 },
  { key: 'swirlSpeed', label: 'Swirl speed', type: 'range', default: 1.45, min: -3, max: 3, step: 0.05 },
  { key: 'windDirection', label: 'Wind direction', type: 'range', default: 28, min: -180, max: 180, step: 1 },
  { key: 'windStrength', label: 'Wind strength', type: 'range', default: 1.05, min: 0, max: 3, step: 0.05 },
  { key: 'tumble', label: 'Tumble amount', type: 'range', default: 1.2, min: 0, max: 3, step: 0.05 },
], { position: 'top-right', title: 'Wind field' });
fpsMeter({ position: 'bottom-left' });

const petalGeometry = createPetalGeometry();
const petalMaterial = new THREE.MeshStandardMaterial({
  color: '#fff4e8',
  vertexColors: true,
  roughness: 0.58,
  metalness: 0.02,
  emissive: '#351812',
  emissiveIntensity: 0.36,
  side: THREE.DoubleSide,
  flatShading: false,
});
let petalMesh = null;
let clusterSeeds = [];
let currentSignature = '';
let totalPetals = 0;
let matrices = null;

const dummy = new THREE.Object3D();
const position = new THREE.Vector3();
const scale = new THREE.Vector3();
const quaternion = new THREE.Quaternion();
const euler = new THREE.Euler();
const color = new THREE.Color();
const wind = new THREE.Vector3();
const swirl = new THREE.Vector3();

const exposed = {
  petalCount: () => totalPetals,
  clusterCount: () => Number(controlsPanel.values.clusterCount),
  fps: () => Math.round(frameFps),
};
if (window.AuraSlice?.expose) {
  for (const [name, getter] of Object.entries(exposed)) window.AuraSlice.expose(name, getter);
}
let frameFps = 0;

function createPetalGeometry() {
  // A folded, solid petal: two faces, a raised ridge, and closed edge walls.
  const ring = [
    [-0.52, 0.00], [-0.32, 0.38], [0.00, 0.66], [0.32, 0.38],
    [0.52, 0.00], [0.29, -0.34], [0.00, -0.58], [-0.29, -0.34],
  ];
  const vertices = [];
  for (let i = 0; i < 8; i++) vertices.push(ring[i][0], ring[i][1], i % 2 ? 0.015 : 0);
  vertices.push(0, 0, 0.11); // front ridge
  for (let i = 0; i < 8; i++) vertices.push(ring[i][0], ring[i][1], i % 2 ? -0.045 : -0.03);
  vertices.push(0, 0, -0.075); // back ridge
  const indices = [];
  for (let i = 0; i < 8; i++) {
    const n = (i + 1) % 8;
    indices.push(8, i, n); // front
    indices.push(17, 9 + n, 9 + i); // back
    indices.push(i, 9 + i, n, n, 9 + i, 9 + n); // edge wall
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  return geometry;
}

function hash(n) {
  const x = Math.sin(n * 12.9898 + 78.233) * 43758.5453;
  return x - Math.floor(x);
}

function rebuild(next) {
  const clusterCount = Math.max(1, Math.round(next.clusterCount));
  const petalsPerCluster = Math.max(1, Math.round(next.petalsPerCluster));
  totalPetals = clusterCount * petalsPerCluster;
  totalPetals = Math.min(totalPetals, 18000);
  if (petalMesh) scene.remove(petalMesh);
  petalMesh = new THREE.InstancedMesh(petalGeometry, petalMaterial, totalPetals);
  petalMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  petalMesh.frustumCulled = false;
  matrices = {
    cluster: new Uint16Array(totalPetals),
    radius: new Float32Array(totalPetals),
    phase: new Float32Array(totalPetals),
    height: new Float32Array(totalPetals),
    spin: new Float32Array(totalPetals),
    tilt: new Float32Array(totalPetals),
    size: new Float32Array(totalPetals),
  };
  clusterSeeds = [];
  const palette = ['#f7c59f', '#ffdca8', '#e9a8a1', '#d9b8e8', '#f5e7c9'];
  const perClusterActual = Math.ceil(totalPetals / clusterCount);
  let index = 0;
  for (let c = 0; c < clusterCount; c++) {
    clusterSeeds.push({
      x: (hash(c * 7 + 1) - 0.5) * 13,
      y: (hash(c * 7 + 2) - 0.5) * 5.0,
      z: (hash(c * 7 + 3) - 0.5) * 8,
      phase: hash(c * 7 + 4) * Math.PI * 2,
      wobble: hash(c * 7 + 5) * Math.PI * 2,
    });
    for (let j = 0; j < perClusterActual && index < totalPetals; j++, index++) {
      const q = hash(index * 5 + 11);
      matrices.cluster[index] = c;
      matrices.radius[index] = Math.sqrt(q);
      matrices.phase[index] = hash(index * 5 + 12) * Math.PI * 2;
      matrices.height[index] = (hash(index * 5 + 13) - 0.5) * 1.8;
      matrices.spin[index] = 0.55 + hash(index * 5 + 14) * 1.15;
      matrices.tilt[index] = hash(index * 5 + 15) * Math.PI * 2;
      matrices.size[index] = 0.75 + hash(index * 5 + 16) * 0.58;
      color.set(palette[Math.floor(hash(index * 3 + 19) * palette.length)]);
      petalMesh.setColorAt(index, color);
    }
  }
  if (petalMesh.instanceColor) petalMesh.instanceColor.needsUpdate = true;
  scene.add(petalMesh);
  countStrong.textContent = totalPetals.toLocaleString();
}

function updateSignature(values) {
  return [values.clusterCount, values.petalsPerCluster].join('|');
}

rebuild(controlsPanel.values);
currentSignature = updateSignature(controlsPanel.values);

onFrame((dt, elapsed) => {
  const values = controlsPanel.values;
  const signature = updateSignature(values);
  if (signature !== currentSignature) {
    currentSignature = signature;
    rebuild(values);
  }
  frameFps = dt > 0 ? 1 / dt : frameFps;
  if (!petalMesh) return;

  const clusterCount = clusterSeeds.length;
  const perCluster = Math.ceil(totalPetals / clusterCount);
  const radius = Number(values.clusterRadius);
  const swirlSpeed = Number(values.swirlSpeed);
  const tumble = Number(values.tumble);
  const petalScale = Number(values.petalScale);
  const angle = Number(values.windDirection) * Math.PI / 180;
  const strength = Number(values.windStrength);
  wind.set(Math.cos(angle), 0, Math.sin(angle));
  const cross = new THREE.Vector3(-wind.z, 0, wind.x);
  const travel = elapsed * (0.7 + strength * 1.35);

  for (let i = 0; i < totalPetals; i++) {
    const c = matrices.cluster[i];
    const seed = clusterSeeds[c];
    const localAngle = matrices.phase[i] + elapsed * swirlSpeed * (0.7 + matrices.spin[i] * 0.34) + seed.phase;
    const radial = radius * (0.14 + matrices.radius[i] * 0.86);
    swirl.set(
      Math.cos(localAngle) * radial,
      matrices.height[i] + Math.sin(localAngle * 1.7 + seed.wobble) * radius * 0.12,
      Math.sin(localAngle) * radial,
    );
    const lane = ((travel + c * 1.71) % 19) - 9.5;
    const centreX = seed.x + wind.x * lane + cross.x * Math.sin(elapsed * 0.34 + seed.wobble) * 0.8;
    const centreY = seed.y + Math.sin(elapsed * 0.7 + seed.wobble) * 0.55;
    const centreZ = seed.z + wind.z * lane + cross.z * Math.sin(elapsed * 0.34 + seed.wobble) * 0.8;
    position.set(centreX + swirl.x, centreY + swirl.y, centreZ + swirl.z);

    euler.set(
      Math.sin(elapsed * 1.8 * matrices.spin[i] + matrices.phase[i]) * tumble,
      localAngle + Math.PI * 0.5 + Math.sin(elapsed * 0.9 + matrices.phase[i]) * tumble * 0.75,
      matrices.tilt[i] + Math.cos(elapsed * 1.35 + matrices.phase[i]) * tumble,
      'XYZ'
    );
    quaternion.setFromEuler(euler);
    dummy.position.copy(position);
    dummy.quaternion.copy(quaternion);
    const s = petalScale * matrices.size[i];
    scale.set(s, s, s * 0.42);
    dummy.scale.copy(scale);
    dummy.updateMatrix();
    petalMesh.setMatrixAt(i, dummy.matrix);
  }
  petalMesh.instanceMatrix.needsUpdate = true;
});