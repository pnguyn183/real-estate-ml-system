import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  Bot,
  Box,
  BrainCircuit,
  CheckCircle2,
  CloudCog,
  Database,
  Gauge,
  HardDrive,
  Monitor,
  Network,
  PackageOpen,
  Pause,
  Play,
  Radio,
  RotateCcw,
  ServerCog,
  ShieldCheck,
  SlidersHorizontal,
  Workflow,
  ZoomIn,
  ZoomOut,
  type LucideIcon,
} from 'lucide-react';

type NodeGroupId =
  | 'input'
  | 'kafka'
  | 'processing'
  | 'storage'
  | 'serving'
  | 'telemetry'
  | 'control'
  | 'research';

type NodeKind = 'real' | 'synthetic' | 'extraction' | 'observe' | 'control' | 'research';
type EdgeKind = 'data' | 'synthetic' | 'extraction' | 'metrics' | 'control' | 'research';
type FocusMode = 'none' | 'node' | 'flow';

interface SampleValue {
  key: string;
  value: string;
}

interface DiagramNode {
  id: string;
  group: NodeGroupId;
  kind: NodeKind;
  title: string;
  subtitle: string;
  summary: string;
  icon: LucideIcon;
  x: number;
  y: number;
  width?: number;
  height?: number;
  members?: string[];
  input: string[];
  actions: string[];
  output: string[];
  sample: SampleValue[];
}

interface DiagramEdge {
  id: string;
  from: string;
  to: string;
  kind: EdgeKind;
  label?: string;
  dashed?: boolean;
  bidirectional?: boolean;
}

interface FlowStep {
  nodeIds: string[];
  edgeIds: string[];
  status?: string;
}

interface FlowScenario {
  id: string;
  label: string;
  shortLabel: string;
  description: string;
  steps: FlowStep[];
}

interface DiagramGroup {
  id: string;
  title: string;
  x: number;
  y: number;
  width: number;
  height: number;
  topLevel?: boolean;
}

const CANVAS_WIDTH = 2700;
const CANVAS_HEIGHT = 1040;
const DEFAULT_NODE_WIDTH = 190;
const DEFAULT_NODE_HEIGHT = 84;
const STEP_DURATION_MS = 760;

const groups: DiagramGroup[] = [
  { id: 'data-plane', title: 'Data Pipeline', x: 20, y: 18, width: 1690, height: 1002, topLevel: true },
  { id: 'operations', title: 'Monitoring & Control', x: 1730, y: 18, width: 950, height: 1002, topLevel: true },
  { id: 'input', title: 'Ingestion', x: 45, y: 70, width: 250, height: 910 },
  { id: 'kafka', title: 'Kafka', x: 325, y: 70, width: 330, height: 910 },
  { id: 'processing', title: 'Processing', x: 685, y: 70, width: 330, height: 910 },
  { id: 'storage', title: 'Storage & Training', x: 1045, y: 70, width: 320, height: 910 },
  { id: 'serving', title: 'Model Serving', x: 1395, y: 70, width: 300, height: 910 },
  { id: 'telemetry', title: 'Telemetry', x: 1760, y: 70, width: 280, height: 650 },
  { id: 'control', title: 'Feedback Control', x: 2070, y: 70, width: 580, height: 910 },
  { id: 'research', title: 'Offline Research', x: 1760, y: 750, width: 280, height: 230 },
];

const nodes: DiagramNode[] = [
  {
    id: 'sources',
    group: 'input',
    kind: 'real',
    title: 'Alonhadat / Homedy',
    subtitle: 'Chỉ thu thập khi được bật trong cấu hình',
    summary: 'Hai nguồn công khai cung cấp trang tin; bộ thu thập chỉ hoạt động khi quản trị viên chủ động bật.',
    icon: Radio,
    x: 75,
    y: 170,
    input: ['Trang danh sách và trang chi tiết từ nguồn được cho phép.'],
    actions: ['Đọc nội dung nguồn, giữ URL và thông tin xuất xứ.', 'Giới hạn tốc độ và số lần thử lại riêng cho từng nguồn.'],
    output: ['Payload nguồn được chuyển cho lớp adapter chung.'],
    sample: [
      { key: 'source', value: 'alonhadat' },
      { key: 'crawl_mode', value: 'opt-in' },
      { key: 'url', value: '/nha-dat/listing-demo-001' },
    ],
  },
  {
    id: 'adapters',
    group: 'input',
    kind: 'real',
    title: 'Source Adapters',
    subtitle: 'Canonical Schema v2',
    summary: 'Adapter của từng nguồn ánh xạ tên trường và kiểu dữ liệu về schema chung, đồng thời giữ thông tin nguồn trước khi gửi bản ghi vào Kafka.',
    icon: Workflow,
    x: 75,
    y: 450,
    height: 96,
    input: ['Payload theo cấu trúc riêng của từng website.'],
    actions: ['Chuẩn hóa về lược đồ dữ liệu chung v2.', 'Dùng URL làm khóa Kafka để giữ thứ tự cập nhật của cùng một tin.'],
    output: ['Bản tin JSON ban đầu có định danh nguồn và đơn vị gốc.'],
    sample: [
      { key: 'schema_version', value: '2' },
      { key: 'message_key', value: 'listing-demo-001' },
      { key: 'property_type', value: 'apartment' },
    ],
  },
  {
    id: 'stress-agent',
    group: 'input',
    kind: 'synthetic',
    title: 'Stress Agent',
    subtitle: 'Synthetic workload',
    summary: 'Tạo một lượng tải hữu hạn và có thể chạy lại theo cùng điều kiện mà không trộn dữ liệu kiểm thử vào tập huấn luyện.',
    icon: Gauge,
    x: 75,
    y: 750,
    height: 100,
    input: ['Kịch bản tải, seed, số bản ghi và giới hạn tốc độ hiện hành.'],
    actions: ['Sinh bản ghi có cờ is_synthetic để nhận diện dữ liệu kiểm thử.', 'Tuân thủ giới hạn tiếp nhận và tốc độ do bộ điều khiển cấp.'],
    output: ['Tải thử chỉ đi vào real_estate_stress_raw.'],
    sample: [
      { key: 'seed', value: '20261123' },
      { key: 'is_synthetic', value: 'true' },
      { key: 'topic', value: 'real_estate_stress_raw' },
    ],
  },
  {
    id: 'kafka-info',
    group: 'kafka',
    kind: 'real',
    title: 'Kafka Cluster',
    subtitle: '3 brokers · 7 topics',
    summary: 'Một Kafka cluster gồm ba broker chạy trên cùng một máy. Mỗi topic ứng dụng có ba partition, replication factor 3 và min ISR 2.',
    icon: Network,
    x: 380,
    y: 105,
    width: 220,
    height: 102,
    members: ['Broker 1', 'Broker 2', 'Broker 3'],
    input: ['Cấu hình topic do kafka-init áp dụng.'],
    actions: ['Sao chép phân vùng giữa ba broker.', 'Đệm chênh lệch giữa tốc độ gửi và tốc độ xử lý.'],
    output: ['Bảy topic: raw, features, stress raw, stress features và ba topic trích xuất. Hai topic features chỉ dùng ghi vết, không có consumer.'],
    sample: [
      { key: 'brokers', value: '3 · cùng một máy chủ' },
      { key: 'partitions', value: '3 / topic' },
      { key: 'replication', value: 'RF3 · min ISR2' },
    ],
  },
  {
    id: 'raw-topic',
    group: 'kafka',
    kind: 'real',
    title: 'real_estate_raw',
    subtitle: 'Listings input',
    summary: 'Topic nhận bản tin từ Source Adapters và phân phối theo khóa URL.',
    icon: PackageOpen,
    x: 380,
    y: 270,
    width: 220,
    input: ['Bản tin đã đưa về lược đồ dữ liệu chung.'],
    actions: ['Chọn phân vùng theo khóa.', 'Giữ thông điệp đến khi Processor xử lý và xác nhận offset.'],
    output: ['Bản ghi được giao cho một Processor trong cùng nhóm xử lý.'],
    sample: [
      { key: 'partition', value: 'P0 / P1 / P2' },
      { key: 'key', value: 'listing-demo-001' },
      { key: 'payload', value: 'canonical raw JSON' },
    ],
  },
  {
    id: 'stress-topic',
    group: 'kafka',
    kind: 'synthetic',
    title: 'real_estate_stress_raw',
    subtitle: 'Synthetic input',
    summary: 'Topic tải thử dùng chung cụm Processor nhưng giữ cờ nhận diện để chuyển sang cơ sở dữ liệu kiểm thử.',
    icon: PackageOpen,
    x: 380,
    y: 420,
    width: 220,
    input: ['Record từ Stress Agent.'],
    actions: ['Phân phối tải theo ba phân vùng.', 'Giữ dấu nguồn dữ liệu kiểm thử xuyên suốt luồng.'],
    output: ['Processor xử lý bản ghi nhưng không đưa dữ liệu này vào tập huấn luyện.'],
    sample: [
      { key: 'origin', value: 'stress-agent' },
      { key: 'is_synthetic', value: 'true' },
      { key: 'database_route', value: 'real_estate_stress_db' },
    ],
  },
  {
    id: 'ai-input',
    group: 'kafka',
    kind: 'extraction',
    title: 'real_estate_ai_input',
    subtitle: 'Extraction requests',
    summary: 'Nhận các bản ghi thiếu trường bắt buộc nhưng vẫn còn đủ văn bản nguồn để trích xuất.',
    icon: PackageOpen,
    x: 380,
    y: 570,
    width: 220,
    input: ['Bản tin nguồn, danh sách trường còn thiếu và thông tin truy vết yêu cầu.'],
    actions: ['Tách nhóm xử lý trích xuất khỏi Processor.', 'Dùng URL và request ID làm khóa truy vết.'],
    output: ['Yêu cầu được giao cho Extraction Agent.'],
    sample: [
      { key: 'missing_fields', value: 'price_vnd · area_m2' },
      { key: 'request_id', value: 'extract-demo-001' },
      { key: 'source_text', value: 'đã redaction khi đánh giá' },
    ],
  },
  {
    id: 'ai-results',
    group: 'kafka',
    kind: 'extraction',
    title: 'real_estate_ai_results',
    subtitle: 'Validated output',
    summary: 'Đưa kết quả trích xuất đã qua kiểm tra lược đồ và bằng chứng trở lại Processor.',
    icon: PackageOpen,
    x: 380,
    y: 720,
    width: 220,
    input: ['Kết quả thành công hoặc thông tin lỗi có biên nhận.'],
    actions: ['Giữ nguyên bản tin nguồn.', 'Yêu cầu Processor kiểm tra lại trước khi ghép dữ liệu.'],
    output: ['Processor tiếp tục lưu bền vững rồi mới xác nhận offset.'],
    sample: [
      { key: 'status', value: 'validated' },
      { key: 'price_vnd', value: '8.000.000.000' },
      { key: 'evidence', value: 'source span matched' },
    ],
  },
  {
    id: 'ai-dlq',
    group: 'kafka',
    kind: 'extraction',
    title: 'real_estate_ai_dlq',
    subtitle: 'Dead-letter queue',
    summary: 'Lưu lỗi cuối cùng hoặc kết quả không hợp lệ để truy vết và xử lý thủ công.',
    icon: PackageOpen,
    x: 380,
    y: 870,
    width: 220,
    input: ['Yêu cầu sai cấu trúc từ Agent, hoặc kết quả không đạt hậu kiểm từ Processor.'],
    actions: ['Ghi lý do, nhà cung cấp, số lần thử và biên nhận.', 'Không tự động nhập vào training_features.'],
    output: ['Bản ghi có thể được rà soát hoặc chạy lại theo quy trình riêng.'],
    sample: [
      { key: 'terminal', value: 'true' },
      { key: 'reason', value: 'schema_or_evidence_rejected' },
      { key: 'review', value: 'manual' },
    ],
  },
  {
    id: 'workers',
    group: 'processing',
    kind: 'real',
    title: 'Processor Cluster',
    subtitle: '3 workers · 1 consumer group',
    summary: 'Ba Processor cùng một consumer group xử lý tin đăng, dữ liệu kiểm thử và kết quả trích xuất. Mỗi Processor chỉ commit offset sau khi xử lý và lưu kết quả.',
    icon: ServerCog,
    x: 740,
    y: 180,
    width: 220,
    height: 108,
    members: ['Processor 1', 'Processor 2', 'Processor 3'],
    input: ['real_estate_raw, real_estate_stress_raw và real_estate_ai_results.'],
    actions: ['Lưu dữ liệu ban đầu, chuẩn hóa giá/diện tích, bổ sung địa lý và kiểm tra hợp lệ.', 'Cập nhật MongoDB/checkpoint; chuyển sang trích xuất khi thiếu trường.', 'Ghi best-effort vào topic features để kiểm tra; topic này không có consumer.', 'Chỉ xác nhận offset sau khi nhánh hợp lệ, không hợp lệ hoặc lỗi đã được lưu bền vững.'],
    output: ['MongoDB dữ liệu vận hành, MongoDB dữ liệu kiểm thử hoặc yêu cầu trích xuất có biên nhận.'],
    sample: [
      { key: 'consumer_group', value: 'real_estate_training_pipeline' },
      { key: 'workers', value: 'processor · processor-2 · processor-3' },
      { key: 'commit', value: 'manual after durable handling' },
    ],
  },
  {
    id: 'extraction',
    group: 'processing',
    kind: 'extraction',
    title: 'Extraction Agent',
    subtitle: 'Chỉ chạy khi bản ghi thiếu trường',
    summary: 'Agent chỉ dùng LLM để bổ sung trường còn thiếu; bộ nhớ đệm, thử lại, giới hạn tốc độ và kiểm tra bằng chứng bao quanh lời gọi nhà cung cấp.',
    icon: Bot,
    x: 740,
    y: 500,
    width: 220,
    height: 112,
    input: ['Yêu cầu từ real_estate_ai_input và trạng thái/bộ nhớ đệm trong MongoDB.'],
    actions: ['Bộ định tuyến chọn nhà cung cấp và mô hình.', 'Đọc JSON theo cấu trúc bắt buộc, kiểm tra lược đồ và bằng chứng.', 'Xuất kết quả hợp lệ hoặc chuyển lỗi cuối cùng sang DLQ.'],
    output: ['Kết quả quay về Processor qua ai_results; lỗi cuối cùng đi vào ai_dlq.'],
    sample: [
      { key: 'mode', value: 'chỉ bổ sung trường còn thiếu' },
      { key: 'cache', value: 'khóa băm nội dung' },
      { key: 'output', value: 'JSON theo lược đồ bắt buộc' },
    ],
  },
  {
    id: 'extraction-llm',
    group: 'processing',
    kind: 'extraction',
    title: 'Extraction LLM',
    subtitle: 'Chỉ bổ sung trường dữ liệu',
    summary: 'Nhà cung cấp nhận yêu cầu trích xuất có giới hạn và không có quyền ghi dữ liệu cuối cùng hoặc điều khiển Docker.',
    icon: BrainCircuit,
    x: 740,
    y: 820,
    width: 220,
    height: 94,
    input: ['Văn bản nguồn đã định dạng cùng lược đồ kết quả.'],
    actions: ['Tạo JSON ứng viên cho các trường được yêu cầu.'],
    output: ['Phản hồi JSON quay lại Extraction Agent để kiểm tra.'],
    sample: [
      { key: 'permission', value: 'no database write' },
      { key: 'task', value: 'trích xuất có cấu trúc' },
      { key: 'response', value: 'JSON ứng viên' },
    ],
  },
  {
    id: 'real-db',
    group: 'storage',
    kind: 'real',
    title: 'MongoDB',
    subtitle: 'training_features',
    summary: 'Lưu dữ liệu ban đầu, dữ liệu đã chuẩn hóa, checkpoint và phần dữ liệu đủ điều kiện cho mô hình.',
    icon: Database,
    x: 1100,
    y: 150,
    width: 210,
    height: 96,
    input: ['Bản ghi vận hành đã xử lý và có thông tin nguồn gốc.'],
    actions: ['Ghi mới hoặc cập nhật theo URL/fingerprint.', 'Tách collection cho dữ liệu ban đầu, hợp lệ, không hợp lệ, lỗi thô, checkpoint và audit.'],
    output: ['Dịch vụ huấn luyện chỉ đọc phần dữ liệu vận hành đủ điều kiện.'],
    sample: [
      { key: 'database', value: 'real_estate_db' },
      { key: 'collection', value: 'training_features' },
      { key: 'is_synthetic', value: 'false' },
    ],
  },
  {
    id: 'stress-db',
    group: 'storage',
    kind: 'synthetic',
    title: 'MongoDB · Stress DB',
    subtitle: 'real_estate_stress_db',
    summary: 'Cơ sở dữ liệu riêng lưu kết quả tải thử để đo luồng xử lý mà không trộn vào tập huấn luyện.',
    icon: Database,
    x: 1100,
    y: 380,
    width: 210,
    height: 96,
    input: ['Bản ghi có cờ is_synthetic sau khi được Processor xử lý.'],
    actions: ['Lưu kết quả và biên nhận của lượt thử tải.', 'Không tham gia truy vấn dữ liệu huấn luyện chính.'],
    output: ['Dữ liệu phục vụ kiểm thử và audit tải.'],
    sample: [
      { key: 'database', value: 'real_estate_stress_db' },
      { key: 'training_eligible', value: 'false' },
      { key: 'purpose', value: 'kiểm thử tải có kiểm soát' },
    ],
  },
  {
    id: 'trainer',
    group: 'storage',
    kind: 'real',
    title: 'Model Trainer',
    subtitle: 'Chỉ dùng dữ liệu đủ điều kiện',
    summary: 'Dịch vụ huấn luyện tách khỏi luồng xử lý liên tục và chỉ chạy khi có quyền huấn luyện cùng hạn mức tài nguyên hợp lệ.',
    icon: BrainCircuit,
    x: 1100,
    y: 620,
    width: 210,
    height: 96,
    input: ['training_features từ dữ liệu vận hành, đủ số mẫu và đạt quy tắc dữ liệu.'],
    actions: ['Chuẩn bị đặc trưng, huấn luyện chuỗi xử lý và ghi chỉ số/tệp mô hình.', 'Tuân thủ training_allowed và quy trình chờ xử lý xong trước khi dừng.'],
    output: ['Tệp mô hình có phiên bản cùng thông tin mô tả.'],
    sample: [
      { key: 'data_scope', value: 'dữ liệu vận hành đủ điều kiện' },
      { key: 'service', value: 'tách khỏi Processor' },
      { key: 'lease', value: 'quyền huấn luyện có thời hạn' },
    ],
  },
  {
    id: 'model',
    group: 'storage',
    kind: 'real',
    title: 'Versioned Price Model',
    subtitle: 'artifacts/models',
    summary: 'Mô hình và thông tin mô tả có phiên bản để API nạp đúng tệp phục vụ dự đoán giá rao.',
    icon: Box,
    x: 1100,
    y: 850,
    width: 210,
    height: 96,
    input: ['Pipeline đã huấn luyện, lược đồ đặc trưng và các chỉ số đánh giá.'],
    actions: ['Ghi joblib và metadata theo phiên bản.', 'API kiểm tra khả năng nạp trước khi báo sẵn sàng.'],
    output: ['Tệp mô hình dùng để dự đoán.'],
    sample: [
      { key: 'target', value: 'giá rao của tin đăng' },
      { key: 'format', value: 'joblib + metadata JSON' },
      { key: 'consumer', value: 'FastAPI' },
    ],
  },
  {
    id: 'api',
    group: 'serving',
    kind: 'real',
    title: 'FastAPI',
    subtitle: 'health · ready · predict · batch',
    summary: 'Dịch vụ API có xác thực, phân quyền và kiểm tra mô hình đã sẵn sàng trước khi phục vụ dự đoán.',
    icon: CloudCog,
    x: 1450,
    y: 230,
    width: 190,
    height: 104,
    input: ['Yêu cầu đã xác thực và tệp mô hình đúng phiên bản.'],
    actions: ['Kiểm tra dữ liệu gửi vào và quyền tài khoản.', 'Dự đoán một hoặc nhiều bản ghi rồi trả thông tin kèm kết quả.'],
    output: ['Kết quả dự đoán JSON hoặc thông báo lỗi trạng thái/quyền rõ ràng.'],
    sample: [
      { key: 'port', value: '8000' },
      { key: 'endpoint', value: 'POST /predict' },
      { key: 'auth', value: 'bearer token' },
    ],
  },
  {
    id: 'ui',
    group: 'serving',
    kind: 'real',
    title: 'Giao diện',
    subtitle: 'Cổng 3000',
    summary: 'Trang công khai minh họa hệ thống; khu vực sau đăng nhập gọi FastAPI qua đường dẫn /api.',
    icon: Monitor,
    x: 1450,
    y: 520,
    width: 190,
    height: 96,
    input: ['Thông tin bất động sản nhập qua biểu mẫu và phản hồi từ FastAPI.'],
    actions: ['Hiển thị sơ đồ kiến trúc và gửi yêu cầu dự đoán sau khi đăng nhập.', 'Hiển thị thông tin mô hình và chức năng quản trị theo quyền tài khoản.'],
    output: ['Giá chào bán tham khảo và thông tin giải thích.'],
    sample: [
      { key: 'port', value: '3000' },
      { key: 'proxy', value: '/api → FastAPI' },
      { key: 'screen', value: 'public demo + workspace' },
    ],
  },
  {
    id: 'runtime-metrics',
    group: 'telemetry',
    kind: 'observe',
    title: 'Runtime Metrics',
    subtitle: 'Docker · VM · Host',
    summary: 'Các nguồn đo tách biệt cho biết mức sử dụng container, Docker Engine, RAM/swap của VM và RAM máy chủ.',
    icon: HardDrive,
    x: 1805,
    y: 110,
    width: 190,
    height: 88,
    input: ['Docker stats, Docker info, /proc/meminfo trong VM và bản ghi bộ nhớ máy chủ.'],
    actions: ['Đọc CPU/RAM theo đúng phạm vi; không gộp số đo của máy chủ, VM và container.'],
    output: ['Số đo có thời điểm ghi nhận cho bộ thu số liệu điều tiết.'],
    sample: [
      { key: 'scopes', value: 'container · Docker Engine · VM · máy chủ' },
      { key: 'memory', value: 'byte + tỷ lệ còn khả dụng' },
      { key: 'mode', value: 'chỉ đọc số liệu' },
    ],
  },
  {
    id: 'signals',
    group: 'telemetry',
    kind: 'observe',
    title: 'Telemetry Collector',
    subtitle: 'Controller input',
    summary: 'Thành phần này đọc trực tiếp offset Kafka, chỉ số của Processor và số đo Docker/VM/máy chủ để tạo một bản ghi trạng thái đồng thời.',
    icon: Activity,
    x: 1805,
    y: 280,
    width: 190,
    height: 112,
    input: ['Một topic Kafka được chọn, ba địa chỉ chỉ số của Processor và số đo Docker/VM/máy chủ.'],
    actions: ['Tính tốc độ vào, thông lượng xử lý, tổng độ trễ hàng đợi, p95, tỷ lệ lỗi và mức dùng tài nguyên.', 'Gắn thời điểm, đơn vị và phạm vi đo; dữ liệu điều tiết không đi qua Prometheus.'],
    output: ['Dữ liệu có cấu trúc cho Agent điều tiết, bộ điều khiển theo luật và mô hình dự báo tải.'],
    sample: [
      { key: 'traffic', value: 'records/s' },
      { key: 'tail_latency', value: 'p95 / p99' },
      { key: 'saturation', value: 'lag + CPU/RAM' },
    ],
  },
  {
    id: 'prometheus',
    group: 'telemetry',
    kind: 'observe',
    title: 'Prometheus',
    subtitle: 'Thu thập mỗi 15 giây',
    summary: 'Thu chỉ số từ bộ lấy dữ liệu nguồn, ba Processor, dịch vụ huấn luyện, hai Agent và chính Prometheus theo cấu hình.',
    icon: Gauge,
    x: 1805,
    y: 470,
    width: 190,
    input: ['Scraper, ba Processor, Model Trainer, Extraction Agent, Stress Agent và Prometheus.'],
    actions: ['Lưu chuỗi số liệu theo thời gian, tính histogram/quantile và đánh giá quy tắc cảnh báo.'],
    output: ['Chuỗi số liệu để Grafana truy vấn và hiển thị.'],
    sample: [
      { key: 'port', value: '9090' },
      { key: 'interval', value: '15s' },
      { key: 'targets', value: 'scraper · processors · trainer · agents · self' },
    ],
  },
  {
    id: 'grafana',
    group: 'telemetry',
    kind: 'observe',
    title: 'Grafana',
    subtitle: '3 dashboards',
    summary: 'Hiển thị luồng xử lý, hoạt động của Agent và tình trạng tiếp nhận dữ liệu từ nguồn số liệu Prometheus.',
    icon: Monitor,
    x: 1805,
    y: 620,
    width: 190,
    height: 88,
    input: ['Các truy vấn Prometheus trong cùng khoảng thời gian.'],
    actions: ['Hiển thị thông lượng, độ trễ hàng đợi, độ trễ đuôi, hoạt động trích xuất/thử tải và tình trạng nguồn.'],
    output: ['Bảng theo dõi phục vụ vận hành và trình diễn.'],
    sample: [
      { key: 'port', value: '3001' },
      { key: 'dashboards', value: 'pipeline · agent · ingestion' },
      { key: 'datasource', value: 'Prometheus' },
    ],
  },
  {
    id: 'control-agent',
    group: 'control',
    kind: 'control',
    title: 'LLM Feedback Control Agent',
    subtitle: 'Admission · Training · Resources',
    summary: 'Agent đọc số liệu vận hành và chính sách hiện hành để đề xuất tốc độ, quyền huấn luyện, tài nguyên hoặc hành động với container.',
    icon: Bot,
    x: 2110,
    y: 120,
    width: 210,
    height: 112,
    input: ['Bản ghi trạng thái, bằng chứng về năng lực máy và lịch sử quyết định.'],
    actions: ['Gọi primary hoặc fallback LLM.', 'Chuyển AgentDecision sang Safety Guard.'],
    output: ['Đề xuất có lý do, tốc độ, quyền huấn luyện, tài nguyên và danh sách container.'],
    sample: [
      { key: 'state', value: 'light / normal / heavy' },
      { key: 'policy', value: 'bounded lease' },
      { key: 'execution', value: 'bắt buộc qua kiểm tra an toàn' },
    ],
  },
  {
    id: 'control-llm',
    group: 'control',
    kind: 'control',
    title: 'Primary & Fallback LLM',
    subtitle: 'AgentDecision schema',
    summary: 'Mô hình phân tích bản ghi trạng thái và trả quyết định theo lược đồ; mô hình không gọi Docker trực tiếp.',
    icon: BrainCircuit,
    x: 2395,
    y: 120,
    width: 210,
    height: 112,
    input: ['Chỉ dẫn hệ thống, số liệu vận hành và giới hạn hành động.'],
    actions: ['Chọn trạng thái, tốc độ và hành động trong phạm vi cho phép.'],
    output: ['AgentDecision có cấu trúc quay về Agent điều tiết.'],
    sample: [
      { key: 'routing', value: 'primary → fallback' },
      { key: 'output', value: 'strict JSON' },
      { key: 'docker_access', value: 'none' },
    ],
  },
  {
    id: 'guard',
    group: 'control',
    kind: 'control',
    title: 'Safety Guard',
    subtitle: 'Schema · Freshness · Limits',
    summary: 'Safety Guard dùng quy tắc cố định để kiểm tra đề xuất trước khi chuyển cho Actuator.',
    icon: ShieldCheck,
    x: 2110,
    y: 340,
    width: 210,
    height: 96,
    input: ['AgentDecision, chính sách hiện tại và trạng thái đang chạy.'],
    actions: ['Kiểm tra lược đồ JSON, độ mới, thời hạn, danh sách cho phép, giới hạn, RAM, quan hệ phụ thuộc và thời gian chờ.'],
    output: ['Hành động được chấp thuận, thu hẹp hoặc từ chối kèm lý do.'],
    sample: [
      { key: 'mode', value: 'fail closed' },
      { key: 'checks', value: 'lease · RAM · dependency' },
      { key: 'result', value: 'approved / rejected' },
    ],
  },
  {
    id: 'actuator',
    group: 'control',
    kind: 'control',
    title: 'Actuator',
    subtitle: 'Rate · Training · Resources',
    summary: 'Bộ thực thi chỉ nhận hành động đã qua kiểm tra an toàn và ghi biên nhận để vòng đo tiếp theo xác nhận.',
    icon: SlidersHorizontal,
    x: 2110,
    y: 570,
    width: 210,
    height: 118,
    input: ['Hành động đã được Safety Guard chấp thuận.'],
    actions: ['Cập nhật tốc độ tiếp nhận hoặc quyền huấn luyện.', 'Điều chỉnh CPU/RAM trong giới hạn.', 'Tạm ngừng phát tải mới khi cần chờ xử lý hết hàng đợi; Processor vẫn tiếp tục xử lý.'],
    output: ['Biên nhận chính sách/hành động và trạng thái mới của hệ thống.'],
    sample: [
      { key: 'rate', value: 'records/s lease' },
      { key: 'resource', value: 'bounded CPU/RAM' },
      { key: 'receipt', value: 'decision → action → outcome' },
    ],
  },
  {
    id: 'lifecycle',
    group: 'control',
    kind: 'control',
    title: 'Container Lifecycle',
    subtitle: 'trainer · Grafana · mongo-express',
    summary: 'Chỉ các dịch vụ phụ trong danh sách cho phép mới có thể được dừng hoặc bật qua bộ thực thi vòng đời.',
    icon: HardDrive,
    x: 2395,
    y: 570,
    width: 210,
    height: 108,
    input: ['Hành động vòng đời đã qua kiểm tra quan hệ phụ thuộc, quyền sở hữu, RAM và thời gian chờ.'],
    actions: ['Dừng hoặc bật đúng container ID.', 'Giữ biên nhận khôi phục và kiểm tra tình trạng sau hành động.'],
    output: ['Trạng thái container đã xác minh.'],
    sample: [
      { key: 'default_allowlist', value: 'trainer · grafana · mongo-express' },
      { key: 'required', value: 'guard + receipt' },
      { key: 'core_pipeline', value: 'protected' },
    ],
  },
  {
    id: 'rule-baseline',
    group: 'control',
    kind: 'control',
    title: 'Rule-Based Controller',
    subtitle: 'Baseline',
    summary: 'Bộ điều khiển theo luật dùng cùng số liệu đầu vào để tạo nhánh so sánh riêng với Agent dùng LLM.',
    icon: Workflow,
    x: 2395,
    y: 800,
    width: 210,
    height: 92,
    input: ['Cùng tín hiệu tải và các ngưỡng chính sách cố định.'],
    actions: ['Điều chỉnh tốc độ theo bộ luật có thể chạy lại.'],
    output: ['Tốc độ tiếp nhận cho Stress Agent và chỉ số đối chứng.'],
    sample: [
      { key: 'type', value: 'đối chứng theo luật cố định' },
      { key: 'input', value: 'cùng số liệu đầu vào' },
      { key: 'output', value: 'tốc độ trong giới hạn' },
    ],
  },
  {
    id: 'forecast',
    group: 'research',
    kind: 'research',
    title: 'Load Forecast',
    subtitle: '5 / 10 phút · Offline evaluation',
    summary: 'Dự báo được chia tập theo thời gian, so với phương pháp giữ nguyên giá trị gần nhất và chưa nối vào bộ điều khiển vận hành.',
    icon: Activity,
    x: 1805,
    y: 805,
    width: 190,
    height: 112,
    input: ['Chuỗi số liệu vận hành có thời điểm ghi nhận và tốc độ yêu cầu.'],
    actions: ['Tạo đặc trưng trễ, chia tập theo thời gian và đánh giá riêng từng khoảng dự báo.', 'Điều kiện sẵn sàng bảo vệ bước tích hợp điều khiển dự báo sau này.'],
    output: ['Tệp mô hình dự báo thử nghiệm; không tự phát hành động trong hệ thống đang chạy.'],
    sample: [
      { key: 'horizons', value: '300s · 600s' },
      { key: 'baseline', value: 'persistence' },
      { key: 'controller_link', value: 'chỉ dùng trong nghiên cứu ngoại tuyến' },
    ],
  },
];

const edges: DiagramEdge[] = [
  { id: 'sources-adapters', from: 'sources', to: 'adapters', kind: 'data' },
  { id: 'kafka-info-raw', from: 'kafka-info', to: 'raw-topic', kind: 'data' },
  { id: 'kafka-info-stress', from: 'kafka-info', to: 'stress-topic', kind: 'synthetic' },
  { id: 'adapters-raw', from: 'adapters', to: 'raw-topic', kind: 'data' },
  { id: 'stress-stress-topic', from: 'stress-agent', to: 'stress-topic', kind: 'synthetic' },
  { id: 'raw-workers', from: 'raw-topic', to: 'workers', kind: 'data' },
  { id: 'stress-topic-workers', from: 'stress-topic', to: 'workers', kind: 'synthetic' },
  { id: 'workers-real-db', from: 'workers', to: 'real-db', kind: 'data', label: 'tin hợp lệ' },
  { id: 'workers-stress-db', from: 'workers', to: 'stress-db', kind: 'synthetic', label: 'bản ghi kiểm thử' },
  { id: 'workers-ai-input', from: 'workers', to: 'ai-input', kind: 'extraction', label: 'thiếu trường', dashed: true },
  { id: 'ai-input-extraction', from: 'ai-input', to: 'extraction', kind: 'extraction' },
  { id: 'extraction-llm', from: 'extraction', to: 'extraction-llm', kind: 'extraction', bidirectional: true },
  { id: 'extraction-results', from: 'extraction', to: 'ai-results', kind: 'extraction', label: 'kết quả đã kiểm tra' },
  { id: 'results-workers', from: 'ai-results', to: 'workers', kind: 'extraction', label: 'kiểm tra lại + hợp nhất' },
  { id: 'extraction-dlq', from: 'extraction', to: 'ai-dlq', kind: 'extraction', label: 'yêu cầu lỗi' },
  { id: 'workers-ai-dlq', from: 'workers', to: 'ai-dlq', kind: 'extraction', label: 'hậu kiểm không đạt', dashed: true },
  { id: 'real-db-trainer', from: 'real-db', to: 'trainer', kind: 'data' },
  { id: 'trainer-model', from: 'trainer', to: 'model', kind: 'data' },
  { id: 'model-api', from: 'model', to: 'api', kind: 'data', bidirectional: true },
  { id: 'api-ui', from: 'api', to: 'ui', kind: 'data', bidirectional: true },
  { id: 'prometheus-grafana', from: 'prometheus', to: 'grafana', kind: 'metrics' },
  { id: 'adapters-prometheus', from: 'adapters', to: 'prometheus', kind: 'metrics', label: 'chỉ số nguồn', dashed: true },
  { id: 'workers-prometheus', from: 'workers', to: 'prometheus', kind: 'metrics', label: 'chỉ số xử lý', dashed: true },
  { id: 'extraction-prometheus', from: 'extraction', to: 'prometheus', kind: 'metrics', dashed: true },
  { id: 'stress-prometheus', from: 'stress-agent', to: 'prometheus', kind: 'metrics', dashed: true },
  { id: 'trainer-prometheus', from: 'trainer', to: 'prometheus', kind: 'metrics', dashed: true },
  { id: 'raw-signals', from: 'raw-topic', to: 'signals', kind: 'metrics', label: 'offset topic được chọn', dashed: true },
  { id: 'stress-signals', from: 'stress-topic', to: 'signals', kind: 'metrics', label: 'topic điều tiết mặc định', dashed: true },
  { id: 'workers-signals', from: 'workers', to: 'signals', kind: 'metrics', label: 'kết quả xử lý', dashed: true },
  { id: 'runtime-signals', from: 'runtime-metrics', to: 'signals', kind: 'metrics', label: 'CPU / RAM / trạng thái', dashed: true },
  { id: 'signals-agent', from: 'signals', to: 'control-agent', kind: 'control' },
  { id: 'agent-llm', from: 'control-agent', to: 'control-llm', kind: 'control', bidirectional: true },
  { id: 'agent-guard', from: 'control-agent', to: 'guard', kind: 'control' },
  { id: 'agent-actuator-safety', from: 'control-agent', to: 'actuator', kind: 'control', label: 'tạm ngừng an toàn', dashed: true },
  { id: 'guard-actuator', from: 'guard', to: 'actuator', kind: 'control' },
  { id: 'actuator-lifecycle', from: 'actuator', to: 'lifecycle', kind: 'control' },
  { id: 'signals-rule', from: 'signals', to: 'rule-baseline', kind: 'control', label: 'cùng số liệu', dashed: true },
  { id: 'signals-forecast', from: 'signals', to: 'forecast', kind: 'research', label: 'chuỗi số liệu lịch sử', dashed: true },
  { id: 'actuator-stress', from: 'actuator', to: 'stress-agent', kind: 'control', label: 'tốc độ tiếp nhận', dashed: true },
  { id: 'actuator-workers', from: 'actuator', to: 'workers', kind: 'control', label: 'điều chỉnh tài nguyên', dashed: true },
  { id: 'actuator-trainer', from: 'actuator', to: 'trainer', kind: 'control', label: 'quyền / tài nguyên', dashed: true },
  { id: 'lifecycle-runtime', from: 'lifecycle', to: 'runtime-metrics', kind: 'metrics', label: 'đo lại trạng thái', dashed: true },
  { id: 'rule-stress', from: 'rule-baseline', to: 'stress-agent', kind: 'control', label: 'tốc độ đối chứng', dashed: true },
];

function linearSteps(path: string[]): FlowStep[] {
  return path.map((nodeId, index) => {
    if (index === 0) return { nodeIds: [nodeId], edgeIds: [] };
    const edge = edges.find((candidate) => edgeMatchesPair(candidate, path[index - 1], nodeId));
    if (!edge) throw new Error(`Missing diagram edge: ${path[index - 1]} -> ${nodeId}`);
    return { nodeIds: [nodeId], edgeIds: [edge.id] };
  });
}

const scenarios: FlowScenario[] = [
  {
    id: 'crawl-to-model',
    label: 'Dữ liệu từ nguồn đến mô hình',
    shortLabel: 'Nguồn dữ liệu → mô hình',
    description: 'Tin được thu thập, chuẩn hóa, lưu bền vững rồi dịch vụ riêng mới huấn luyện mô hình.',
    steps: linearSteps(['sources', 'adapters', 'raw-topic', 'workers', 'real-db', 'trainer', 'model']),
  },
  {
    id: 'prediction',
    label: 'Dự đoán giá cho người dùng',
    shortLabel: 'Dự đoán giá',
    description: 'Yêu cầu đi từ giao diện tới API và kết quả quay lại theo chiều ngược lại.',
    steps: linearSteps(['ui', 'api', 'model', 'api', 'ui']),
  },
  {
    id: 'extraction',
    label: 'Hoạt động của Extraction Agent',
    shortLabel: 'Extraction Agent',
    description: 'Bản ghi thiếu trường được trích xuất, hậu kiểm rồi ghép lại.',
    steps: linearSteps(['sources', 'adapters', 'raw-topic', 'workers', 'ai-input', 'extraction', 'extraction-llm', 'extraction', 'ai-results', 'workers', 'real-db']),
  },
  {
    id: 'stress',
    label: 'Hoạt động của Stress Agent',
    shortLabel: 'Stress Agent',
    description: 'Tải có seed đi vào topic và MongoDB riêng, không dùng để huấn luyện.',
    steps: linearSteps(['stress-agent', 'stress-topic', 'workers', 'stress-db']),
  },
  {
    id: 'monitoring',
    label: 'Theo dõi vận hành',
    shortLabel: 'Theo dõi vận hành',
    description: 'Các dịch vụ gửi chỉ số tới Prometheus; Grafana đọc và trình bày.',
    steps: [
      {
        nodeIds: ['adapters', 'workers', 'extraction', 'stress-agent', 'trainer'],
        edgeIds: [],
        status: 'Năm nhóm dịch vụ phát chỉ số; Prometheus đồng thời tự theo dõi chính nó.',
      },
      {
        nodeIds: ['prometheus'],
        edgeIds: ['adapters-prometheus', 'workers-prometheus', 'extraction-prometheus', 'stress-prometheus', 'trainer-prometheus'],
        status: 'Prometheus thu và lưu chuỗi số liệu theo chu kỳ 15 giây.',
      },
      {
        nodeIds: ['grafana'],
        edgeIds: ['prometheus-grafana'],
        status: 'Grafana truy vấn Prometheus để hiển thị ba bảng theo dõi.',
      },
    ],
  },
  {
    id: 'agent-control',
    label: 'Hoạt động của LLM Feedback Control Agent',
    shortLabel: 'LLM Feedback Control',
    description: 'Số liệu hội tụ, LLM đề xuất, bộ kiểm tra duyệt, hệ thống áp dụng rồi đo lại.',
    steps: [
      {
        nodeIds: ['stress-topic', 'workers', 'runtime-metrics'],
        edgeIds: [],
        status: 'Bộ thu đọc Kafka, kết quả Processor và tài nguyên Docker/VM/máy chủ.',
      },
      {
        nodeIds: ['signals'],
        edgeIds: ['stress-signals', 'workers-signals', 'runtime-signals'],
        status: 'Các nguồn hợp thành một bản ghi có thời điểm, phạm vi và đơn vị rõ ràng.',
      },
      ...linearSteps(['signals', 'control-agent', 'control-llm', 'control-agent', 'guard', 'actuator']).slice(1),
      {
        nodeIds: ['stress-agent'],
        edgeIds: ['actuator-stress'],
        status: 'Chỉ hành động tốc độ đã được duyệt được gửi tới Stress Agent.',
      },
      {
        nodeIds: ['stress-topic'],
        edgeIds: ['stress-stress-topic'],
        status: 'Tải được phát theo giới hạn mới vào topic kiểm thử.',
      },
      {
        nodeIds: ['workers'],
        edgeIds: ['stress-topic-workers'],
        status: 'Processor tiếp tục xử lý phần tải đã được tiếp nhận.',
      },
      {
        nodeIds: ['stress-topic', 'workers', 'runtime-metrics'],
        edgeIds: [],
        status: 'Vòng đo tiếp theo đọc lại Kafka, kết quả xử lý và tài nguyên.',
      },
      {
        nodeIds: ['signals'],
        edgeIds: ['stress-signals', 'workers-signals', 'runtime-signals'],
        status: 'Số liệu mới xác nhận tác động trước khi Agent đưa ra quyết định tiếp theo.',
      },
    ],
  },
  {
    id: 'agent-lifecycle',
    label: 'Agent điều hành vòng đời container',
    shortLabel: 'Dừng / bật container',
    description: 'Hai quyết định LLM riêng biệt, có kiểm tra và số liệu mới ở giữa.',
    steps: [
      ...linearSteps(['signals', 'control-agent', 'control-llm', 'control-agent', 'guard', 'actuator', 'lifecycle']),
      {
        nodeIds: ['runtime-metrics'],
        edgeIds: ['lifecycle-runtime'],
        status: 'Dịch vụ được dừng; hệ thống đo lại RAM, trạng thái và quan hệ phụ thuộc.',
      },
      {
        nodeIds: ['signals'],
        edgeIds: ['runtime-signals'],
        status: 'Số liệu mới được ghi nhận; tốc độ tiếp nhận vẫn bằng 0 trong lúc chờ quyết định tiếp theo.',
      },
      ...linearSteps(['signals', 'control-agent', 'control-llm', 'control-agent', 'guard', 'actuator', 'lifecycle']).slice(1),
      {
        nodeIds: ['runtime-metrics'],
        edgeIds: ['lifecycle-runtime'],
        status: 'Dịch vụ được bật lại sau khi kiểm tra RAM và phụ thuộc; trạng thái được đo lại.',
      },
      {
        nodeIds: ['signals'],
        edgeIds: ['runtime-signals'],
        status: 'Vòng đo sau khôi phục xác nhận trạng thái trước khi hệ thống tiếp tục.',
      },
    ],
  },
  {
    id: 'forecast',
    label: 'Đánh giá dự báo tải',
    shortLabel: 'Dự báo tải',
    description: 'Chuỗi số liệu lịch sử dùng để đánh giá mô hình, chưa điều khiển hệ thống.',
    steps: [
      { nodeIds: ['signals'], edgeIds: [], status: 'Nhiều bản ghi được lưu theo thứ tự thời gian, không phải một mẫu đơn lẻ.' },
      { nodeIds: ['forecast'], edgeIds: ['signals-forecast'], status: 'Dự báo 5/10 phút được đánh giá ngoại tuyến và không phát hành động vận hành.' },
    ],
  },
];

const nodeKindStyles: Record<NodeKind, string> = {
  real: 'border-flow-data/60 bg-flow-data/10 text-flow-data',
  synthetic: 'border-flow-synthetic/60 bg-flow-synthetic/10 text-flow-synthetic',
  extraction: 'border-flow-extraction/60 bg-flow-extraction/10 text-flow-extraction',
  observe: 'border-muted/60 bg-muted/10 text-muted',
  control: 'border-success/60 bg-success/10 text-success',
  research: 'border-flow-research/60 border-dashed bg-flow-research/10 text-flow-research',
};

const edgeColors: Record<EdgeKind, string> = {
  data: 'rgb(var(--flow-data))',
  synthetic: 'rgb(var(--flow-synthetic))',
  extraction: 'rgb(var(--flow-extraction))',
  metrics: 'rgb(var(--color-muted))',
  control: 'rgb(var(--color-success))',
  research: 'rgb(var(--flow-research))',
};

const nodeById = new Map(nodes.map((node) => [node.id, node]));

function nodeSize(node: DiagramNode) {
  return {
    width: node.width ?? DEFAULT_NODE_WIDTH,
    height: node.height ?? DEFAULT_NODE_HEIGHT,
  };
}

function edgeGeometry(edge: DiagramEdge) {
  const source = nodeById.get(edge.from);
  const target = nodeById.get(edge.to);
  if (!source || !target) return null;

  const sourceSize = nodeSize(source);
  const targetSize = nodeSize(target);
  const sourceCenter = { x: source.x + sourceSize.width / 2, y: source.y + sourceSize.height / 2 };
  const targetCenter = { x: target.x + targetSize.width / 2, y: target.y + targetSize.height / 2 };
  const dx = targetCenter.x - sourceCenter.x;
  const dy = targetCenter.y - sourceCenter.y;

  const start = { ...sourceCenter };
  const end = { ...targetCenter };
  let path: string;

  if (Math.abs(dx) >= Math.abs(dy)) {
    start.x += dx >= 0 ? sourceSize.width / 2 : -sourceSize.width / 2;
    end.x += dx >= 0 ? -targetSize.width / 2 : targetSize.width / 2;
    const bend = Math.max(48, Math.abs(end.x - start.x) * 0.42);
    const direction = dx >= 0 ? 1 : -1;
    path = `M ${start.x} ${start.y} C ${start.x + bend * direction} ${start.y}, ${end.x - bend * direction} ${end.y}, ${end.x} ${end.y}`;
  } else {
    start.y += dy >= 0 ? sourceSize.height / 2 : -sourceSize.height / 2;
    end.y += dy >= 0 ? -targetSize.height / 2 : targetSize.height / 2;
    const bend = Math.max(42, Math.abs(end.y - start.y) * 0.42);
    const direction = dy >= 0 ? 1 : -1;
    path = `M ${start.x} ${start.y} C ${start.x} ${start.y + bend * direction}, ${end.x} ${end.y - bend * direction}, ${end.x} ${end.y}`;
  }

  return {
    path,
    labelX: (start.x + end.x) / 2,
    labelY: (start.y + end.y) / 2,
  };
}

function edgeMatchesPair(edge: DiagramEdge, from: string, to: string) {
  return (
    (edge.from === from && edge.to === to)
    || (edge.bidirectional && edge.from === to && edge.to === from)
  );
}

export default function InteractivePipeline() {
  const [scenarioId, setScenarioId] = useState(scenarios[0].id);
  const [selectedNodeId, setSelectedNodeId] = useState(scenarios[0].steps[0].nodeIds[0]);
  const [focusMode, setFocusMode] = useState<FocusMode>('none');
  const [stepIndex, setStepIndex] = useState(-1);
  const [isRunning, setIsRunning] = useState(false);
  const [isComplete, setIsComplete] = useState(false);
  const [zoom, setZoom] = useState(0.5);
  const canvasViewport = useRef<HTMLDivElement>(null);

  const scenario = scenarios.find((item) => item.id === scenarioId) ?? scenarios[0];
  const selectedNode = nodeById.get(selectedNodeId) ?? nodes[0];
  const currentStep = focusMode === 'flow' && stepIndex >= 0 ? scenario.steps[stepIndex] : null;
  const currentNodeIds = new Set(currentStep?.nodeIds ?? []);
  const currentNodes = (currentStep?.nodeIds ?? [])
    .map((nodeId) => nodeById.get(nodeId))
    .filter((node): node is DiagramNode => Boolean(node));

  useEffect(() => {
    if (!isRunning || stepIndex < 0) return undefined;

    const timer = window.setTimeout(() => {
      if (stepIndex >= scenario.steps.length - 1) {
        setIsRunning(false);
        setIsComplete(true);
        return;
      }
      const next = stepIndex + 1;
      setStepIndex(next);
      setSelectedNodeId(scenario.steps[next].nodeIds[0]);
    }, STEP_DURATION_MS);

    return () => window.clearTimeout(timer);
  }, [isRunning, scenario.steps, stepIndex]);

  const activeEdgeIds = useMemo(
    () => new Set(focusMode === 'flow' && !isComplete && stepIndex >= 0 ? scenario.steps[stepIndex].edgeIds : []),
    [focusMode, isComplete, scenario.steps, stepIndex],
  );

  const completedEdgeIds = useMemo(() => {
    const result = new Set<string>();
    if (focusMode !== 'flow') return result;
    if (isComplete) {
      scenario.steps.forEach((step) => step.edgeIds.forEach((edgeId) => result.add(edgeId)));
      return result;
    }
    for (let index = 0; index < Math.max(stepIndex, 0); index += 1) {
      scenario.steps[index].edgeIds.forEach((edgeId) => result.add(edgeId));
    }
    return result;
  }, [focusMode, isComplete, scenario.steps, stepIndex]);

  const visitedNodeIds = useMemo(() => {
    const result = new Set<string>();
    if (focusMode !== 'flow' || stepIndex < 0) return result;
    scenario.steps.slice(0, stepIndex + 1).forEach((step) => {
      step.nodeIds.forEach((nodeId) => result.add(nodeId));
    });
    return result;
  }, [focusMode, scenario.steps, stepIndex]);

  const scenarioEdgeOrders = useMemo(() => {
    const result = new Map<string, number[]>();
    let order = 0;
    scenario.steps.forEach((step) => {
      if (step.edgeIds.length === 0) return;
      order += 1;
      step.edgeIds.forEach((edgeId) => {
        const values = result.get(edgeId) ?? [];
        if (!values.includes(order)) values.push(order);
        result.set(edgeId, values);
      });
    });
    return result;
  }, [scenario.steps]);

  const visibleEdgeIds = useMemo(() => {
    if (focusMode === 'flow') return new Set(scenarioEdgeOrders.keys());
    if (focusMode === 'node') {
      return new Set(
        edges
          .filter((edge) => edge.from === selectedNode.id || edge.to === selectedNode.id)
          .map((edge) => edge.id),
      );
    }
    return new Set<string>();
  }, [focusMode, scenarioEdgeOrders, selectedNode.id]);

  const incomingEdges = edges.filter((edge) => edge.to === selectedNode.id || (edge.bidirectional && edge.from === selectedNode.id));
  const outgoingEdges = edges.filter((edge) => edge.from === selectedNode.id || (edge.bidirectional && edge.to === selectedNode.id));

  const flowStatus = useMemo(() => {
    if (focusMode === 'none') return 'Chọn một luồng chính hoặc bấm vào một thành phần để hiện các mũi tên liên quan.';
    if (focusMode === 'node') return `Đang xem các kết nối trực tiếp của “${selectedNode.title}”.`;
    if (isComplete) return `Luồng “${scenario.label}” đã hoàn tất.`;
    if (stepIndex < 0) return `Sẵn sàng chạy luồng “${scenario.label}”.`;
    const step = scenario.steps[stepIndex];
    const titles = step.nodeIds.map((nodeId) => nodeById.get(nodeId)?.title).filter(Boolean).join(', ');
    const detail = step.status ?? `Đang mô phỏng tại ${titles}.`;
    return isRunning ? detail : `Đang tạm dừng. ${detail}`;
  }, [focusMode, isComplete, isRunning, scenario.label, scenario.steps, selectedNode.title, stepIndex]);

  function resetFlow(nextScenario: FlowScenario = scenario) {
    setStepIndex(-1);
    setIsRunning(false);
    setIsComplete(false);
    setSelectedNodeId(nextScenario.steps[0].nodeIds[0]);
  }

  function selectScenario(nextScenario: FlowScenario) {
    setScenarioId(nextScenario.id);
    setFocusMode('flow');
    resetFlow(nextScenario);
  }

  function startFlow() {
    setStepIndex(0);
    setSelectedNodeId(scenario.steps[0].nodeIds[0]);
    setIsComplete(false);
    setIsRunning(true);
  }

  function toggleFlow() {
    if (stepIndex < 0 || isComplete) {
      startFlow();
      return;
    }
    setIsRunning((running) => !running);
  }

  function selectNode(nodeId: string) {
    setSelectedNodeId(nodeId);
    setFocusMode('node');
    if (isRunning) setIsRunning(false);
  }

  function fitCanvas() {
    const viewport = canvasViewport.current;
    if (!viewport) return;
    const { paddingLeft, paddingRight } = window.getComputedStyle(viewport);
    const availableWidth = viewport.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight);
    setZoom(Math.max(0.1, Math.min(1, Math.floor(availableWidth / CANVAS_WIDTH * 100) / 100)));
    viewport.scrollLeft = 0;
  }

  const primaryLabel = isRunning
    ? 'Tạm dừng'
    : stepIndex >= 0 && !isComplete
      ? 'Tiếp tục'
      : isComplete
        ? 'Chạy lại luồng'
        : 'Chạy luồng minh họa';

  return (
    <div className="mt-10 overflow-hidden rounded-2xl border border-line/70 bg-surface shadow-2xl shadow-accent/10">
      <div className="border-b border-line/70 px-4 py-5 sm:px-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <p className="max-w-xl text-sm leading-6 text-secondary">
            Chọn một luồng để chạy mô phỏng hoặc bấm vào một thành phần để xem chi tiết và các kết nối.
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={toggleFlow}
              disabled={focusMode !== 'flow'}
              className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-action px-4 py-2.5 text-sm font-semibold text-on-action transition hover:bg-action-hover focus:outline-none focus:ring-2 focus:ring-accent focus:ring-offset-2 focus:ring-offset-canvas disabled:cursor-not-allowed disabled:opacity-40"
            >
              {isRunning ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
              {primaryLabel}
            </button>
            <button
              type="button"
              onClick={() => resetFlow()}
              disabled={stepIndex < 0}
              className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-line px-4 py-2.5 text-sm font-semibold text-ink transition hover:bg-subtle focus:outline-none focus:ring-2 focus:ring-accent disabled:cursor-not-allowed disabled:opacity-40"
            >
              <RotateCcw className="h-4 w-4" /> Đặt lại
            </button>
          </div>
        </div>

        <div className="mt-5 grid gap-2 sm:grid-cols-2 lg:grid-cols-4" aria-label="Chọn luồng minh họa">
          {scenarios.map((item) => {
            const selected = focusMode === 'flow' && item.id === scenario.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-label={`Chọn luồng ${item.label}`}
                aria-pressed={selected}
                onClick={() => selectScenario(item)}
                className={`rounded-lg border px-3 py-3 text-left transition focus:outline-none focus:ring-2 focus:ring-accent ${selected
                  ? 'border-accent bg-accent/15 text-ink'
                  : 'border-line/70 bg-surface text-secondary hover:border-line hover:bg-subtle'
                }`}
              >
                <span className="block text-sm font-semibold">{item.shortLabel}</span>
                <span className="mt-1 block text-xs leading-5 text-muted">{item.description}</span>
              </button>
            );
          })}
        </div>

        <div className="mt-4 flex flex-col gap-3 rounded-lg border border-line/70 bg-canvas px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-ink" aria-live="polite">{flowStatus}</p>
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium text-muted">Thu phóng</span>
            <button
              type="button"
              aria-label="Hiển thị toàn cảnh"
              onClick={fitCanvas}
              className="h-9 rounded border border-line/70 px-3 text-xs font-semibold text-secondary hover:bg-subtle"
            >
              Toàn cảnh
            </button>
            <button
              type="button"
              aria-label="Thu nhỏ sơ đồ"
              onClick={() => setZoom((value) => Math.max(0.1, Number((value - 0.1).toFixed(2))))}
              className="grid h-9 w-9 place-items-center rounded border border-line/70 text-secondary hover:bg-subtle"
            >
              <ZoomOut className="h-4 w-4" />
            </button>
            <span className="w-12 text-center text-xs font-semibold text-secondary">{Math.round(zoom * 100)}%</span>
            <button
              type="button"
              aria-label="Phóng to sơ đồ"
              onClick={() => setZoom((value) => Math.min(1, Number((value + 0.1).toFixed(2))))}
              className="grid h-9 w-9 place-items-center rounded border border-line/70 text-secondary hover:bg-subtle"
            >
              <ZoomIn className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>

      <div className="border-b border-line/70 bg-canvas/60 px-4 py-3 sm:px-6">
        <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-secondary" aria-label="Chú giải sơ đồ">
          <Legend color="bg-flow-data" label="Dữ liệu vận hành" />
          <Legend color="bg-flow-synthetic" label="Dữ liệu kiểm thử" />
          <Legend color="bg-flow-extraction" label="Trích xuất bổ sung" />
          <Legend color="bg-muted" label="Đo lường" />
          <Legend color="bg-success" label="Điều tiết" />
          <Legend color="bg-flow-research" label="Nghiên cứu ngoại tuyến" dashed />
          <span className="text-muted">Nét đứt: số liệu đo, luồng nghiên cứu hoặc hành động phản hồi</span>
        </div>
      </div>

      <div ref={canvasViewport} className="overflow-auto bg-canvas p-3 sm:p-5" aria-label="Sơ đồ kiến trúc tương tác đầy đủ">
        <div style={{ width: CANVAS_WIDTH * zoom, height: CANVAS_HEIGHT * zoom }}>
          <div
            className="relative overflow-hidden rounded-xl border border-line/70 bg-canvas"
            style={{
              width: CANVAS_WIDTH,
              height: CANVAS_HEIGHT,
              transform: `scale(${zoom})`,
              transformOrigin: 'top left',
              backgroundImage: 'radial-gradient(rgb(var(--color-muted) / 0.16) 1px, transparent 1px)',
              backgroundSize: '22px 22px',
            }}
          >
            {groups.map((group) => (
              <div
                key={group.id}
                className={`pointer-events-none absolute rounded-2xl border ${group.topLevel
                  ? 'border-accent/20 bg-accent/[0.025]'
                  : 'border-line/70 bg-surface/70'
                }`}
                style={{
                  left: group.x,
                  top: group.y,
                  width: group.width,
                  height: group.height,
                  zIndex: group.topLevel ? 0 : 1,
                }}
              >
                <span className={`absolute left-3 top-2 text-xs font-bold uppercase tracking-[0.12em] ${group.topLevel ? 'text-accent' : 'text-muted'}`}>
                  {group.title}
                </span>
              </div>
            ))}

            <svg
              className="pointer-events-none absolute inset-0"
              width={CANVAS_WIDTH}
              height={CANVAS_HEIGHT}
              viewBox={`0 0 ${CANVAS_WIDTH} ${CANVAS_HEIGHT}`}
              aria-hidden="true"
              style={{ zIndex: 2 }}
            >
              <defs>
                <marker id="architecture-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto" markerUnits="strokeWidth">
                  <path d="M0,0 L8,4 L0,8 z" className="fill-muted" />
                </marker>
                <marker id="architecture-arrow-active" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto" markerUnits="strokeWidth">
                  <path d="M0,0 L9,4.5 L0,9 z" className="fill-accent" />
                </marker>
                <marker id="architecture-arrow-complete" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto" markerUnits="strokeWidth">
                  <path d="M0,0 L9,4.5 L0,9 z" className="fill-success" />
                </marker>
              </defs>

              {edges.filter((edge) => visibleEdgeIds.has(edge.id)).map((edge) => {
                const geometry = edgeGeometry(edge);
                if (!geometry) return null;
                const active = activeEdgeIds.has(edge.id);
                const complete = completedEdgeIds.has(edge.id);
                const connected = focusMode === 'node' && (edge.from === selectedNode.id || edge.to === selectedNode.id);
                const color = active ? 'rgb(var(--color-accent))' : complete ? edgeColors.control : edgeColors[edge.kind];
                const marker = active
                  ? 'url(#architecture-arrow-active)'
                  : complete
                    ? 'url(#architecture-arrow-complete)'
                    : 'url(#architecture-arrow)';
                const showLabel = Boolean(edge.label && focusMode === 'node');
                const orderText = focusMode === 'flow' ? scenarioEdgeOrders.get(edge.id)?.join(' / ') : undefined;
                const labelWidth = Math.max(74, (edge.label?.length ?? 0) * 6.2 + 18);
                const orderWidth = Math.max(30, (orderText?.length ?? 0) * 9 + 16);

                return (
                  <g
                    key={edge.id}
                    data-edge-id={edge.id}
                    data-edge-state={active ? 'active' : complete ? 'complete' : 'pending'}
                  >
                    {(active || complete) && (
                      <path
                        className="transition-all duration-300"
                        d={geometry.path}
                        fill="none"
                        stroke={color}
                        strokeWidth="12"
                        strokeOpacity="0.2"
                        strokeLinecap="round"
                        strokeDasharray={edge.dashed ? '8 7' : undefined}
                      />
                    )}
                    <path
                      className="transition-all duration-300"
                      d={geometry.path}
                      fill="none"
                      stroke={color}
                      strokeWidth={active || complete ? 4 : connected ? 2.8 : 2.2}
                      strokeOpacity={active || complete ? 1 : connected ? 0.95 : 0.72}
                      strokeLinecap="round"
                      strokeDasharray={edge.dashed ? '8 7' : undefined}
                      markerEnd={marker}
                      markerStart={edge.bidirectional ? marker : undefined}
                    />
                    {showLabel && (
                      <g transform={`translate(${geometry.labelX - labelWidth / 2} ${geometry.labelY - 11})`}>
                        <rect width={labelWidth} height="22" rx="7" className="fill-surface" stroke={color} strokeOpacity="0.8" />
                        <text x={labelWidth / 2} y="15" textAnchor="middle" fontSize="11" className="fill-ink">
                          {edge.label}
                        </text>
                      </g>
                    )}
                    {orderText && (
                      <g transform={`translate(${geometry.labelX - orderWidth / 2} ${geometry.labelY - 15})`}>
                        <rect width={orderWidth} height="30" rx="15" className="fill-surface" stroke={color} strokeWidth="2" />
                        <text x={orderWidth / 2} y="20" textAnchor="middle" fontSize="14" fontWeight="700" className="fill-ink">
                          {orderText}
                        </text>
                      </g>
                    )}
                  </g>
                );
              })}
            </svg>

            {nodes.map((node) => {
              const Icon = node.icon;
              const size = nodeSize(node);
              const active = currentNodeIds.has(node.id);
              const visited = visitedNodeIds.has(node.id);
              const selected = focusMode !== 'none' && selectedNode.id === node.id;

              return (
                <button
                  key={node.id}
                  type="button"
                  aria-label={`Xem chi tiết ${node.title}`}
                  aria-pressed={selected}
                  onClick={() => selectNode(node.id)}
                  className={`absolute rounded-xl border px-3 py-2 text-left shadow-lg transition focus:outline-none focus:ring-2 focus:ring-accent ${nodeKindStyles[node.kind]} ${active
                    ? 'scale-105 ring-4 ring-accent/40 shadow-accent/30'
                    : selected
                      ? 'ring-2 ring-ink/60'
                      : visited
                        ? 'ring-2 ring-success/50'
                        : 'hover:-translate-y-0.5 hover:border-muted'
                  }`}
                  style={{ left: node.x, top: node.y, width: size.width, height: size.height, zIndex: 4 }}
                >
                  <span className="flex items-start gap-2">
                    <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-current/20 bg-canvas/60">
                      {visited && !active ? <CheckCircle2 className="h-4 w-4 text-success" /> : <Icon className="h-4 w-4" />}
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[13px] font-semibold leading-4 text-ink">{node.title}</span>
                      <span className="mt-1 block text-[10px] leading-3">{node.subtitle}</span>
                    </span>
                  </span>
                  {node.members && (
                    <span className="mt-2 grid grid-cols-3 gap-1.5">
                      {node.members.map((member) => (
                        <span key={member} className="grid min-h-8 place-items-center rounded border border-flow-data/40 bg-canvas px-0.5 text-center text-[11px] font-semibold text-flow-data">
                          {member}
                        </span>
                      ))}
                    </span>
                  )}
                  {active && <span className="absolute -right-1.5 -top-1.5 h-4 w-4 animate-ping rounded-full bg-action-hover" />}
                </button>
              );
            })}

            {currentNodes.map((node, tokenIndex) => (
              <div
                key={node.id}
                className="pointer-events-none absolute grid h-7 w-7 place-items-center rounded-full border-2 border-surface bg-action-hover shadow-[0_0_26px_rgb(var(--color-accent)_/_0.45)] transition-[left,top] duration-700 ease-in-out"
                style={{
                  left: node.x + nodeSize(node).width / 2 - 14,
                  top: node.y + nodeSize(node).height / 2 - 14,
                  zIndex: 6,
                }}
                aria-hidden="true"
              >
                <span className="text-[9px] font-bold text-on-action">{currentNodes.length > 1 ? tokenIndex + 1 : ''}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div id="pipeline-stage-detail" className="bg-canvas p-4 sm:p-6">
        <div className="max-w-4xl">
          <p className="text-sm font-medium text-accent">{groups.find((group) => group.id === selectedNode.group)?.title}</p>
          <h3 className="mt-1 text-2xl font-semibold text-ink">{selectedNode.title}</h3>
          <p className="mt-3 text-base leading-7 text-secondary">{selectedNode.summary}</p>
        </div>

        <div className="mt-6 grid gap-4 lg:grid-cols-[1fr_1.25fr_1fr]">
          <DetailColumn title="Input" items={selectedNode.input} />
          <DetailColumn title="Processing" items={selectedNode.actions} highlight />
          <DetailColumn title="Output" items={selectedNode.output} />
        </div>

        <div className="mt-5 grid gap-4 xl:grid-cols-[1.4fr_1fr]">
          <div className="rounded-xl border border-accent/20 bg-accent/5 p-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-accent">
              <ShieldCheck className="h-4 w-4" /> Ví dụ dữ liệu
            </div>
            <dl className="mt-3 grid gap-3 md:grid-cols-3">
              {selectedNode.sample.map((item) => (
                <div key={item.key} className="rounded-lg border border-line/70 bg-canvas px-3 py-3">
                  <dt className="font-mono text-xs text-accent">{item.key}</dt>
                  <dd className="mt-1 break-words text-sm leading-6 text-secondary">{item.value}</dd>
                </div>
              ))}
            </dl>
          </div>

          <div className="rounded-xl border border-line/70 bg-surface p-4">
            <h4 className="text-sm font-semibold text-ink">Kết nối trực tiếp</h4>
            <div className="mt-3">
              <ConnectionList
                label="Nhận từ"
                edges={incomingEdges}
                currentNodeId={selectedNode.id}
                direction="incoming"
                onSelect={selectNode}
              />
              <ConnectionList
                label="Gửi tới"
                edges={outgoingEdges}
                currentNodeId={selectedNode.id}
                direction="outgoing"
                onSelect={selectNode}
              />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function Legend({ color, label, dashed = false }: { color: string; label: string; dashed?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className={`h-2.5 w-2.5 rounded-full ${color} ${dashed ? 'ring-1 ring-dashed ring-flow-research' : ''}`} />
      {label}
    </span>
  );
}

function DetailColumn({ title, items, highlight = false }: { title: string; items: string[]; highlight?: boolean }) {
  return (
    <section className={`rounded-xl border p-4 ${highlight ? 'border-accent/25 bg-accent/5' : 'border-line/70 bg-surface'}`}>
      <h4 className={`text-base font-semibold ${highlight ? 'text-accent' : 'text-ink'}`}>{title}</h4>
      <ul className="mt-3 space-y-3 text-sm leading-6 text-secondary">
        {items.map((item) => (
          <li key={item} className="flex gap-2">
            <span className={`mt-2 h-1.5 w-1.5 shrink-0 rounded-full ${highlight ? 'bg-action-hover' : 'bg-muted'}`} />
            <span>{item}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function ConnectionList({
  label,
  edges: connectedEdges,
  currentNodeId,
  direction,
  onSelect,
}: {
  label: string;
  edges: DiagramEdge[];
  currentNodeId: string;
  direction: 'incoming' | 'outgoing';
  onSelect: (nodeId: string) => void;
}) {
  const targets = connectedEdges.map((edge) => {
    if (direction === 'incoming') {
      return edge.to === currentNodeId ? edge.from : edge.to;
    }
    return edge.from === currentNodeId ? edge.to : edge.from;
  });

  return (
    <div className="mb-3 last:mb-0">
      <p className="text-xs font-semibold uppercase tracking-wider text-muted">{label}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {targets.length ? targets.map((targetId) => {
          const target = nodeById.get(targetId);
          if (!target) return null;
          return (
            <button
              key={`${direction}-${targetId}`}
              type="button"
              onClick={() => onSelect(targetId)}
              className="rounded-full border border-line/70 bg-surface px-3 py-1.5 text-xs text-secondary transition hover:border-accent/50 hover:text-accent"
            >
              {target.title}
            </button>
          );
        }) : <span className="text-xs text-muted">Không có</span>}
      </div>
    </div>
  );
}
