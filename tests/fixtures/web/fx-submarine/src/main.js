import { createScene, panel, createInput } from 'aura-kit';

const app = document.getElementById('app');
const telemetry = {
  speed: document.getElementById('speed'),
  depth: document.getElementById('depth'),
  heading: document.getElementById('heading'),
  pitch: document.getElementById('pitch'),
  roll: document.getElementById('roll'),
  buoyancy: document.getElementById('buoyancy'),
};

const { THREE, scene, camera, renderer, onFrame } = createScene({
  container: app,
  background: '#03131d',
  camera: 'perspective',
  controls: 'none',
  lights: true,
});
scene.fog = new THREE.FogExp2('#03131d', 0.035);
renderer.outputColorSpace = THREE.SRGBColorSpace;

const tune = panel([
  { key: 'thrustPower', label: 'Thrust power', type: 'range', default: 5.5, min: 0, max: 14, step: 0.1 },
  { key: 'turnRate', label: 'Turn rate', type: 'range', default: 1.55, min: 0, max: 4, step: 0.05 },
  { key: 'ballastRate', label: 'Ballast rate', type: 'range', default: 0.7, min: 0, max: 2, step: 0.05 },
  { key: 'drag', label: 'Fluid drag', type: 'range', default: 0.42, min: 0, max: 2, step: 0.01 },
], { position: 'top-right', title: 'Submersible tuning' });

const input = createInput({
  thrustForward: { keys: ['KeyW'], mouseButtons: [0], gamepadButtons: [7] },
  thrustReverse: { keys: ['KeyS'], mouseButtons: [2], gamepadButtons: [6] },
  pitch: { axis: { negative: ['ArrowDown'], positive: ['ArrowUp'], mouse: 'y', invert: true, gamepadAxis: 1 } },
  yaw: { axis: { negative: ['KeyA'], positive: ['KeyD'], mouse: 'x', gamepadAxis: 0 } },
  roll: { axis: { negative: ['KeyQ'], positive: ['KeyE'], gamepadAxis: 2 } },
  ballastUp: { keys: ['KeyR'], mouseButtons: [1], gamepadButtons: [0] },
  ballastDown: { keys: ['KeyF'], mouseButtons: [3], gamepadButtons: [1] },
}, { pointerLock: true, focusHint: 'bottom' });

const submarine = new THREE.Group();
scene.add(submarine);

const hullMat = new THREE.MeshStandardMaterial({ color: '#b9c8c8', metalness: 0.72, roughness: 0.27 });
const darkMat = new THREE.MeshStandardMaterial({ color: '#263c45', metalness: 0.8, roughness: 0.3 });
const glassMat = new THREE.MeshStandardMaterial({ color: '#54d7e6', emissive: '#0c6875', emissiveIntensity: 0.65, metalness: 0.2, roughness: 0.12 });
const orangeMat = new THREE.MeshStandardMaterial({ color: '#e48342', roughness: 0.38 });

const hull = new THREE.Mesh(new THREE.CylinderGeometry(0.72, 0.72, 3.7, 32), hullMat);
hull.rotation.x = Math.PI / 2;
submarine.add(hull);
const nose = new THREE.Mesh(new THREE.SphereGeometry(0.73, 28, 18), hullMat);
nose.scale.set(1, 1, 1.18); nose.position.z = -1.83; submarine.add(nose);
const noseBand = new THREE.Mesh(new THREE.TorusGeometry(0.73, 0.035, 8, 32), orangeMat);
noseBand.rotation.x = Math.PI / 2; noseBand.position.z = -1.42; submarine.add(noseBand);

const tower = new THREE.Group();
tower.position.set(0, 0.74, 0.15); submarine.add(tower);
const towerBase = new THREE.Mesh(new THREE.BoxGeometry(0.72, 0.25, 0.88), darkMat); tower.add(towerBase);
const towerTop = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.42, 0.53), hullMat); towerTop.position.y = 0.3; tower.add(towerTop);
const periscope = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.055, 0.64, 12), orangeMat); periscope.position.set(0, 0.72, -0.06); tower.add(periscope);
const scopeHead = new THREE.Mesh(new THREE.BoxGeometry(0.18, 0.1, 0.22), orangeMat); scopeHead.position.set(0, 1.04, -0.12); tower.add(scopeHead);

for (const x of [-0.38, 0.38]) {
  const window = new THREE.Mesh(new THREE.SphereGeometry(0.115, 16, 10), glassMat);
  window.scale.set(1, 1, 0.35); window.position.set(x, 0.18, -0.68); submarine.add(window);
}

const finTop = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.82, 1.05), darkMat); finTop.position.set(0, 0.72, 1.22); submarine.add(finTop);
const finBottom = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.62, 0.82), darkMat); finBottom.position.set(0, -0.62, 1.28); submarine.add(finBottom);
const finLeft = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.1, 0.9), darkMat); finLeft.position.set(-0.63, 0, 1.23); submarine.add(finLeft);
const finRight = finLeft.clone(); finRight.position.x = 0.63; submarine.add(finRight);

const propeller = new THREE.Group(); propeller.position.z = 2.08; submarine.add(propeller);
const propHub = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 0.34, 16), orangeMat); propHub.rotation.x = Math.PI / 2; propeller.add(propHub);
for (let i = 0; i < 4; i++) {
  const blade = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.62, 0.08), orangeMat);
  blade.rotation.z = i * Math.PI / 2 + Math.PI / 4; blade.position.x = Math.cos(i * Math.PI / 2 + Math.PI / 4) * 0.23; blade.position.y = Math.sin(i * Math.PI / 2 + Math.PI / 4) * 0.23; propeller.add(blade);
}

// A sparse field of procedural particles gives depth without hiding the vehicle.
const particleCount = 520;
const particlePositions = new Float32Array(particleCount * 3);
let seed = 77;
const rand = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
for (let i = 0; i < particleCount; i++) {
  particlePositions[i * 3] = (rand() - 0.5) * 34;
  particlePositions[i * 3 + 1] = (rand() - 0.5) * 22;
  particlePositions[i * 3 + 2] = (rand() - 0.5) * 34;
}
const particleGeo = new THREE.BufferGeometry();
particleGeo.setAttribute('position', new THREE.BufferAttribute(particlePositions, 3));
const particles = new THREE.Points(particleGeo, new THREE.PointsMaterial({ color: '#7bc6d0', size: 0.035, transparent: true, opacity: 0.45 }));
scene.add(particles);

const position = new THREE.Vector3(0, 0, 0);
const velocity = new THREE.Vector3();
const angularVelocity = new THREE.Vector3(); // local pitch, yaw, roll rates
const forward = new THREE.Vector3(0, 0, -1);
const up = new THREE.Vector3(0, 1, 0);
const right = new THREE.Vector3(1, 0, 0);
const desiredCamera = new THREE.Vector3();
const cameraLook = new THREE.Vector3();
let buoyancy = 0;
let heading = 0;
let attitudePitch = 0;
let attitudeRoll = 0;

function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }
function degrees(rad) { return rad * 180 / Math.PI; }

function telemetryUpdate() {
  const speed = velocity.length();
  const worldForward = forward.clone().applyQuaternion(submarine.quaternion).normalize();
  const worldRight = right.clone().applyQuaternion(submarine.quaternion).normalize();
  const worldUp = up.clone().applyQuaternion(submarine.quaternion).normalize();
  heading = (degrees(Math.atan2(worldForward.x, -worldForward.z)) + 360) % 360;
  attitudePitch = degrees(Math.asin(clamp(worldForward.y, -1, 1)));
  attitudeRoll = degrees(Math.atan2(worldRight.y, worldUp.y));
  telemetry.speed.textContent = `${speed.toFixed(2)} m/s`;
  telemetry.depth.textContent = `${(-position.y).toFixed(2)} m`;
  telemetry.heading.textContent = `${heading.toFixed(0).padStart(3, '0')}°`;
  telemetry.pitch.textContent = `${attitudePitch >= 0 ? '+' : ''}${attitudePitch.toFixed(1)}°`;
  telemetry.roll.textContent = `${attitudeRoll >= 0 ? '+' : ''}${attitudeRoll.toFixed(1)}°`;
  telemetry.buoyancy.textContent = `${buoyancy >= 0 ? '+' : ''}${buoyancy.toFixed(2)}`;
}

if (window.AuraSlice?.expose) {
  AuraSlice.expose('speed', () => velocity.length());
  AuraSlice.expose('depth', () => -position.y);
  AuraSlice.expose('heading', () => heading);
  AuraSlice.expose('pitch', () => attitudePitch);
  AuraSlice.expose('roll', () => attitudeRoll);
  AuraSlice.expose('buoyancy', () => buoyancy);
  AuraSlice.expose('activeInputs', () => ({
    thrust: input.held('thrustForward') || input.held('thrustReverse'),
    pitch: input.axis('pitch'), yaw: input.axis('yaw'), roll: input.axis('roll'),
    ballast: input.held('ballastUp') || input.held('ballastDown'),
  }));
}

onFrame((dt, elapsed) => {
  input.update();
  const thrust = (input.held('thrustForward') ? 1 : 0) - (input.held('thrustReverse') ? 1 : 0);
  const pitchInput = clamp(input.axis('pitch'), -1, 1);
  const yawInput = clamp(input.axis('yaw'), -1, 1);
  const rollInput = clamp(input.axis('roll'), -1, 1);
  const ballastInput = (input.held('ballastUp') ? 1 : 0) - (input.held('ballastDown') ? 1 : 0);
  const drag = tune.values.drag;

  // Ballast changes the neutral buoyancy state; no thrust is involved in depth control.
  buoyancy = clamp(buoyancy + ballastInput * tune.values.ballastRate * dt, -2.2, 2.2);
  const localForward = forward.clone().applyQuaternion(submarine.quaternion);
  velocity.addScaledVector(localForward, thrust * tune.values.thrustPower * dt);
  velocity.y += buoyancy * 1.15 * dt;
  velocity.multiplyScalar(Math.exp(-drag * dt));
  position.addScaledVector(velocity, dt);

  // Independent local angular rates preserve simultaneous pitch + yaw + roll.
  angularVelocity.x += pitchInput * tune.values.turnRate * dt;
  angularVelocity.y += yawInput * tune.values.turnRate * dt;
  angularVelocity.z += rollInput * tune.values.turnRate * dt;
  angularVelocity.multiplyScalar(Math.exp(-drag * 0.8 * dt));
  angularVelocity.clampScalar(-3.2, 3.2);
  const deltaRotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(
    angularVelocity.x * dt, angularVelocity.y * dt, angularVelocity.z * dt, 'XYZ'));
  submarine.quaternion.multiply(deltaRotation).normalize();
  submarine.position.copy(position);
  propeller.rotation.z += thrust * dt * 14;
  particles.rotation.y += dt * 0.004;

  desiredCamera.copy(submarine.position).add(new THREE.Vector3(0, 1.5, 6.8).applyQuaternion(submarine.quaternion));
  camera.position.lerp(desiredCamera, 1 - Math.exp(-dt * 3.2));
  cameraLook.copy(submarine.position).add(new THREE.Vector3(0, 0.1, 0));
  camera.lookAt(cameraLook);
  telemetryUpdate();
});

telemetryUpdate();
