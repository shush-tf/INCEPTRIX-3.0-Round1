import { useMemo, useRef, useState } from 'react';
import { useFrame } from '@react-three/fiber';
import { ContactShadows, Environment, Html, Lightformer, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import type { EnrichedAccount, RingDetail, ThemeMode, TransactionEdge } from '../types';
import { formatDwell, formatINR, getBankAccent, getRiskTone } from '../lib/format';

export interface AxonometricTSGSceneProps {
  ring: RingDetail;
  theme: ThemeMode;
  selectedAccountId: string | null;
  selectedEdgeId: string | null;
  onSelectAccount: (accountId: string) => void;
  onSelectEdge: (txId: string) => void;
  tubeRadialSegments: number;
  reducedMotion: boolean;
}

interface PositionedAccount {
  account: EnrichedAccount;
  x: number;
  z: number;
  baseY: number;
  height: number;
}

interface AnimatedConduitProps {
  edge: TransactionEdge;
  startPos: THREE.Vector3;
  endPos: THREE.Vector3;
  radius: number;
  radialSegments: number;
  isSelected: boolean;
  isSeveredStub: boolean;
  stubSide: 'sender' | 'receiver' | null;
  beadColor: string;
  dangerColor: string;
  conduitColor: string;
  reducedMotion: boolean;
  onSelect: () => void;
}

function AnimatedConduit({
  edge,
  startPos,
  endPos,
  radius,
  radialSegments,
  isSelected,
  isSeveredStub,
  stubSide,
  beadColor,
  dangerColor,
  conduitColor,
  reducedMotion,
  onSelect,
}: AnimatedConduitProps) {
  const beadRef = useRef<THREE.Mesh>(null);
  const [hovered, setHovered] = useState(false);

  const { curve, tubeGeo, stubCapPos } = useMemo(() => {
    const dx = endPos.x - startPos.x;
    const dz = endPos.z - startPos.z;
    const dist = Math.hypot(dx, dz);
    const arcLift = Math.min(2.1, 0.52 + dist * 0.2);

    const fullCurve = new THREE.CubicBezierCurve3(
      startPos.clone(),
      new THREE.Vector3(
        startPos.x + dx * 0.3,
        Math.max(startPos.y, endPos.y) + arcLift,
        startPos.z + dz * 0.22,
      ),
      new THREE.Vector3(
        startPos.x + dx * 0.7,
        Math.max(startPos.y, endPos.y) + arcLift,
        startPos.z + dz * 0.78,
      ),
      endPos.clone(),
    );

    if (isSeveredStub && stubSide) {
      const samplePoints: THREE.Vector3[] = [];
      const steps = 18;
      for (let i = 0; i <= steps; i += 1) {
        const u = i / steps;
        const t = stubSide === 'receiver' ? u * 0.56 : 0.44 + u * 0.56;
        samplePoints.push(fullCurve.getPoint(t));
      }
      const severedCurve = new THREE.CatmullRomCurve3(samplePoints);
      const capPos = stubSide === 'receiver' ? severedCurve.getPoint(1) : severedCurve.getPoint(0);
      return {
        curve: severedCurve,
        tubeGeo: new THREE.TubeGeometry(severedCurve, 22, radius, radialSegments, false),
        stubCapPos: capPos,
      };
    }

    return {
      curve: fullCurve,
      tubeGeo: new THREE.TubeGeometry(fullCurve, 34, radius, radialSegments, false),
      stubCapPos: null as THREE.Vector3 | null,
    };
  }, [startPos, endPos, radius, radialSegments, isSeveredStub, stubSide]);

  const speed = useMemo(() => {
    const dwell = Math.max(45, edge.hop_delta_sec || 120);
    return Math.min(0.62, Math.max(0.11, 72 / dwell));
  }, [edge.hop_delta_sec]);

  useFrame((state) => {
    if (!beadRef.current || reducedMotion) return;
    const t = (state.clock.elapsedTime * speed) % 1;
    beadRef.current.position.copy(curve.getPoint(t));
  });

  const activeColor = isSeveredStub || isSelected || hovered ? dangerColor : conduitColor;

  return (
    <group>
      <mesh
        geometry={tubeGeo}
        onClick={(e) => {
          e.stopPropagation();
          onSelect();
        }}
        onPointerOver={(e) => {
          e.stopPropagation();
          setHovered(true);
          document.body.style.cursor = 'pointer';
        }}
        onPointerOut={() => {
          setHovered(false);
          document.body.style.cursor = 'auto';
        }}
      >
        <meshStandardMaterial
          color={activeColor}
          roughness={isSelected || hovered ? 0.28 : 0.44}
          metalness={isSelected || hovered ? 0.5 : 0.35}
        />
      </mesh>

      <mesh ref={beadRef} position={curve.getPoint(0.5)}>
        <sphereGeometry args={[Math.max(0.065, radius * 1.6), 12, 12]} />
        <meshStandardMaterial
          color={isSeveredStub ? dangerColor : beadColor}
          roughness={0.25}
          metalness={0.7}
        />
      </mesh>

      {stubCapPos && (
        <group position={stubCapPos}>
          <mesh>
            <cylinderGeometry args={[radius * 2.4, radius * 2.4, 0.14, 8]} />
            <meshStandardMaterial color={dangerColor} roughness={0.35} metalness={0.45} />
          </mesh>
        </group>
      )}

      {hovered && (
        <Html position={curve.getPoint(0.5)} center distanceFactor={11} zIndexRange={[20, 0]}>
          <div className="overlay-panel pointer-events-none whitespace-nowrap rounded-md border border-[var(--border-ui)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs text-[var(--text-primary)]">
            <div className="font-mono-num font-semibold">
              {edge.tx_id} · {formatINR(edge.amount_inr)}
            </div>
            <div className="text-[var(--text-secondary)]">
              {edge.rail} ·{' '}
              <span className="font-mono-num">
                {formatDwell(edge.hop_delta_sec, { showPlus: true, zeroLabel: 'Origin' })}
              </span>
              {isSeveredStub ? ' · Severed' : ''}
            </div>
          </div>
        </Html>
      )}
    </group>
  );
}

interface BankSlabProps {
  bankId: string;
  zPos: number;
  width: number;
  isDepressed: boolean;
  theme: ThemeMode;
}

function BankSlab({ bankId, zPos, width, isDepressed, theme }: BankSlabProps) {
  const groupRef = useRef<THREE.Group>(null);
  const accent = getBankAccent(bankId);

  const slabColor = theme === 'light' ? '#FFFFFF' : '#1E293B';
  const wireColor = theme === 'light' ? '#94A3B8' : '#475569';

  useFrame((_, delta) => {
    if (!groupRef.current) return;
    const targetY = isDepressed ? -1.6 : 0;
    groupRef.current.position.y = THREE.MathUtils.damp(
      groupRef.current.position.y,
      targetY,
      5.2,
      Math.min(delta, 0.05),
    );
  });

  return (
    <group ref={groupRef} position={[0, 0, zPos]}>
      <mesh position={[0, -0.1, 0]}>
        <boxGeometry args={[width, 0.16, 1.38]} />
        {isDepressed ? (
          <meshStandardMaterial color={wireColor} wireframe transparent opacity={0.28} />
        ) : (
          <meshStandardMaterial color={slabColor} roughness={0.62} metalness={0.08} />
        )}
      </mesh>

      {isDepressed && (
        <mesh position={[0, -0.1, 0]}>
          <boxGeometry args={[width - 0.06, 0.12, 1.32]} />
          <meshStandardMaterial color={slabColor} transparent opacity={0.14} roughness={0.9} depthWrite={false} />
        </mesh>
      )}

      <mesh position={[0, -0.08, 0.7]}>
        <boxGeometry args={[width, 0.1, 0.04]} />
        <meshStandardMaterial
          color={accent}
          roughness={0.35}
          metalness={0.45}
          transparent={isDepressed}
          opacity={isDepressed ? 0.35 : 1}
        />
      </mesh>

      <Html position={[-width / 2 - 0.65, 0.04, 0]} center distanceFactor={12} zIndexRange={[10, 0]}>
        <div
          className="pointer-events-none flex items-center gap-1.5 whitespace-nowrap rounded border px-2 py-0.5 text-xs font-medium"
          style={{
            borderColor: 'var(--border-ui)',
            backgroundColor: 'var(--bg-surface)',
            color: isDepressed ? 'var(--text-muted)' : 'var(--text-primary)',
            opacity: isDepressed ? 0.6 : 1,
          }}
        >
          <span className="inline-block h-2 w-2 rounded-full" style={{ backgroundColor: accent }} />
          {bankId.replace('BANK_', 'Bank ')}
        </div>
      </Html>
    </group>
  );
}

interface AccountPlinthProps {
  item: PositionedAccount;
  isSelected: boolean;
  isDepressed: boolean;
  theme: ThemeMode;
  onSelect: () => void;
}

function AccountPlinth({ item, isSelected, isDepressed, theme, onSelect }: AccountPlinthProps) {
  const groupRef = useRef<THREE.Group>(null);
  const [hovered, setHovered] = useState(false);

  const { account, x, z, height } = item;
  const riskTone = getRiskTone(account.risk_score);
  const collarColor =
    account.is_external_stub || riskTone === 'critical'
      ? theme === 'light'
        ? '#DC2626'
        : '#EF4444'
      : riskTone === 'warning'
        ? theme === 'light'
          ? '#D97706'
          : '#F59E0B'
        : theme === 'light'
          ? '#059669'
          : '#10B981';

  const bodyColor =
    theme === 'light'
      ? isSelected || hovered
        ? '#E2E8F0'
        : '#CBD5E1'
      : isSelected || hovered
        ? '#475569'
        : '#334155';

  useFrame((_, delta) => {
    if (!groupRef.current) return;
    const targetY = isDepressed ? -1.6 : 0;
    groupRef.current.position.y = THREE.MathUtils.damp(
      groupRef.current.position.y,
      targetY,
      5.2,
      Math.min(delta, 0.05),
    );
  });

  return (
    <group ref={groupRef} position={[x, 0, z]}>
      <mesh
        position={[0, height / 2, 0]}
        onClick={(e) => {
          e.stopPropagation();
          onSelect();
        }}
        onPointerOver={(e) => {
          e.stopPropagation();
          setHovered(true);
          document.body.style.cursor = 'pointer';
        }}
        onPointerOut={() => {
          setHovered(false);
          document.body.style.cursor = 'auto';
        }}
      >
        <cylinderGeometry args={[0.26, 0.3, height, 8]} />
        <meshStandardMaterial
          color={bodyColor}
          roughness={0.48}
          metalness={0.22}
          transparent={account.is_external_stub}
          opacity={account.is_external_stub ? 0.55 : 1}
          wireframe={account.is_external_stub}
        />
      </mesh>

      <mesh position={[0, height + 0.04, 0]}>
        <cylinderGeometry args={[0.29, 0.29, 0.08, 8]} />
        <meshStandardMaterial color={collarColor} roughness={0.35} metalness={0.45} />
      </mesh>

      {(isSelected || hovered) && (
        <mesh position={[0, 0.02, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[0.37, 0.44, 8]} />
          <meshStandardMaterial color={collarColor} roughness={0.35} metalness={0.4} side={THREE.DoubleSide} />
        </mesh>
      )}

      <Html position={[0, height + 0.32, 0]} center distanceFactor={11.5} zIndexRange={[15, 0]}>
        <div
          className="font-mono-num pointer-events-none whitespace-nowrap rounded border px-1.5 py-0.5 text-xs font-medium"
          style={{
            borderColor: isSelected ? 'var(--accent)' : 'var(--border-ui)',
            backgroundColor: isSelected ? 'var(--accent-solid)' : 'var(--bg-surface)',
            color: isSelected ? '#FFFFFF' : 'var(--text-primary)',
          }}
        >
          {account.account_id}
        </div>
      </Html>
    </group>
  );
}

export function AxonometricTSGScene({
  ring,
  theme,
  selectedAccountId,
  selectedEdgeId,
  onSelectAccount,
  onSelectEdge,
  tubeRadialSegments,
  reducedMotion,
}: AxonometricTSGSceneProps) {
  const siloBank = ring.silo_context.active ? ring.silo_context.silo_bank : null;
  const banks = ring.all_banks.length > 0 ? ring.all_banks : ring.banks;

  const bankZMap = useMemo(() => {
    const map = new Map<string, number>();
    const spacing = 1.95;
    banks.forEach((b, i) => {
      map.set(b, (i - (banks.length - 1) / 2) * spacing);
    });
    return map;
  }, [banks]);

  const slabWidth = useMemo(() => Math.max(8.2, ring.accounts.length * 1.45 + 1.8), [ring.accounts.length]);

  const positionedAccounts = useMemo<PositionedAccount[]>(() => {
    const sorted = [...ring.accounts].sort((a, b) => a.chronological_rank - b.chronological_rank);
    const n = sorted.length;
    const usableW = slabWidth - 1.8;
    return sorted.map((acc, idx) => {
      const t = n <= 1 ? 0.5 : idx / (n - 1);
      const x = -usableW / 2 + t * usableW;
      const z = bankZMap.get(acc.bank_id) ?? 0;
      const height = 0.42 + acc.risk_score * 0.92;
      const isDepressed = Boolean(siloBank && acc.bank_id !== siloBank);
      return { account: acc, x, z, baseY: isDepressed ? -1.6 : 0, height };
    });
  }, [ring.accounts, slabWidth, bankZMap, siloBank]);

  const posLookup = useMemo(() => {
    const map = new Map<string, PositionedAccount>();
    positionedAccounts.forEach((p) => map.set(p.account.account_id, p));
    return map;
  }, [positionedAccounts]);

  const maxAmount = useMemo(() => Math.max(1, ...ring.edges.map((e) => e.amount_inr)), [ring.edges]);

  const bgColor = theme === 'light' ? '#F8FAFC' : '#0B0F19';
  const beadColor = theme === 'light' ? '#1D4ED8' : '#60A5FA';
  const dangerColor = theme === 'light' ? '#DC2626' : '#EF4444';
  const conduitColor = theme === 'light' ? '#64748B' : '#94A3B8';

  return (
    <>
      <color attach="background" args={[bgColor]} />

      <ambientLight intensity={theme === 'light' ? 0.85 : 0.52} />
      <directionalLight position={[8, 12, 7]} intensity={theme === 'light' ? 1.05 : 0.9} color="#FFFFFF" />
      <directionalLight position={[-7, 5, -6]} intensity={0.35} color={theme === 'light' ? '#E2E8F0' : '#475569'} />

      <Environment resolution={256}>
        <Lightformer form="rect" intensity={1.6} color="#FFFFFF" scale={[12, 5, 1]} position={[0, 8, 2]} rotation={[Math.PI / 2, 0, 0]} />
        <Lightformer form="rect" intensity={0.9} color="#E2E8F0" scale={[6, 8, 1]} position={[-8, 3, 2]} rotation={[0, Math.PI / 2, 0]} />
      </Environment>

      {banks.map((bankId) => (
        <BankSlab
          key={bankId}
          bankId={bankId}
          zPos={bankZMap.get(bankId) ?? 0}
          width={slabWidth}
          isDepressed={Boolean(siloBank && bankId !== siloBank)}
          theme={theme}
        />
      ))}

      {positionedAccounts.map((item) => (
        <AccountPlinth
          key={item.account.account_id}
          item={item}
          isSelected={selectedAccountId === item.account.account_id}
          isDepressed={Boolean(siloBank && item.account.bank_id !== siloBank)}
          theme={theme}
          onSelect={() => onSelectAccount(item.account.account_id)}
        />
      ))}

      {ring.edges.map((edge) => {
        const s = posLookup.get(edge.sender_id);
        const r = posLookup.get(edge.receiver_id);
        if (!s || !r) return null;

        const startPos = new THREE.Vector3(s.x, s.baseY + s.height + 0.04, s.z);
        const endPos = new THREE.Vector3(r.x, r.baseY + r.height + 0.04, r.z);
        const radius = 0.028 + (edge.amount_inr / maxAmount) * 0.046;

        return (
          <AnimatedConduit
            key={edge.tx_id}
            edge={edge}
            startPos={startPos}
            endPos={endPos}
            radius={radius}
            radialSegments={tubeRadialSegments}
            isSelected={selectedEdgeId === edge.tx_id}
            isSeveredStub={Boolean(siloBank && edge.is_external_stub_edge)}
            stubSide={edge.stub_side}
            beadColor={beadColor}
            dangerColor={dangerColor}
            conduitColor={conduitColor}
            reducedMotion={reducedMotion}
            onSelect={() => onSelectEdge(edge.tx_id)}
          />
        );
      })}

      <ContactShadows
        position={[0, -0.22, 0]}
        opacity={theme === 'light' ? 0.16 : 0.35}
        scale={slabWidth + 6}
        blur={2}
        far={4}
        resolution={256}
      />

      <OrbitControls
        makeDefault
        enableDamping
        dampingFactor={0.07}
        minDistance={5.5}
        maxDistance={22}
        maxPolarAngle={Math.PI / 2.15}
        minPolarAngle={0.22}
        target={[0, 0.35, 0]}
      />
    </>
  );
}
