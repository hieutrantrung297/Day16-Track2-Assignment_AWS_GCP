# LAB 16: Cloud AI Environment Setup trên AWS — Hướng dẫn Thực tế

Hướng dẫn này được viết lại dựa trên quá trình thực hành thực tế, bao gồm các lỗi thường gặp và cách xử lý.

**Mục tiêu:** Triển khai hạ tầng AWS hoàn chỉnh (VPC, Bastion, CPU Node, ALB) bằng Terraform, sau đó chạy benchmark ML (XGBoost) trên instance `r5.2xlarge`.

---

## Kiến trúc tổng quan

```
Internet
    │
    ▼
[ALB - port 80]           ← nhận API request từ ngoài
    │
    ▼
[Bastion Host - t3.micro] ← Public Subnet, cầu nối SSH (Ubuntu AMI)
    │
    ▼
[CPU Node - r5.2xlarge]   ← Private Subnet, chạy ML workload (Amazon Linux 2023)
    │
    ▼ (NAT Gateway)
[Internet]                ← tải packages, dataset
```

---

## Phần 1: Chuẩn bị tài khoản AWS và IAM

### 1.1: Yêu cầu tài khoản
- Phải là tài khoản AWS **trả tiền** (có thẻ ngân hàng đã verify).
- Nếu tài khoản hiện ở dạng Free Plan, vào **AWS Console → Account → Activate full access** trước khi làm lab.
- Tài khoản **AWS Educate / Academy / Learner Lab** bị giới hạn instance type — không dùng được cho lab này.

### 1.2: Tạo IAM Group và gắn quyền
1. Đăng nhập AWS Console bằng tài khoản Root.
2. Tìm **IAM** → **User groups** → **Create group**.
3. Đặt tên: `AI-Lab-Group`.
4. Gắn 4 policies sau:
   - `AmazonEC2FullAccess` — tạo EC2, Security Groups, Key Pairs
   - `AmazonVPCFullAccess` — tạo VPC, Subnet, NAT Gateway, Route Tables
   - `ElasticLoadBalancingFullAccess` — tạo ALB
   - `IAMFullAccess` — tạo IAM Role gắn vào EC2
5. Click **Create user group**.

### 1.3: Tạo IAM User và lấy Access Keys
1. IAM → **Users** → **Create user** → đặt tên `ai-lab-user`.
2. Chọn **Add user to group** → chọn `AI-Lab-Group`.
3. Sau khi tạo xong, vào tab **Security credentials** → **Create access key**.
4. Chọn **Command Line Interface (CLI)** → Next → **Create access key**.
5. **Copy ngay** `Access Key ID` và `Secret Access Key` — không xem lại được sau khi đóng.

> **Lưu ý:** IAM kiểm soát **quyền gọi API**, còn Service Quota kiểm soát **hạn mức tài nguyên**. Đây là 2 lớp độc lập — có đủ quyền IAM vẫn có thể bị chặn bởi quota.

---

## Phần 2: Cài đặt môi trường Local

### 2.1: Cài đặt AWS CLI
Tải và cài từ trang chính thức. Sau khi cài, **mở terminal mới** để PATH được cập nhật, rồi kiểm tra:
```bash
aws --version
# aws-cli/2.x.x ...
```

Cấu hình credentials:
```bash
aws configure
# AWS Access Key ID: <dán key của bạn>
# AWS Secret Access Key: <dán secret key>
# Default region name: us-east-1
# Default output format: json
```

Kiểm tra đăng nhập thành công:
```bash
aws sts get-caller-identity
# Trả về AccountId và UserId là OK
```

### 2.2: Cài đặt Terraform (Windows)
```powershell
winget install HashiCorp.Terraform --accept-source-agreements --accept-package-agreements
```
Sau khi cài, **mở terminal mới** rồi kiểm tra:
```bash
terraform --version
# Terraform v1.x.x
```

### 2.3: Tạo SSH Key Pair
Chạy lệnh này trong **bash** (Git Bash hoặc WSL), **không dùng PowerShell**:
```bash
ssh-keygen -t rsa -b 4096 \
  -f "d:/Documents/AI/track2_AI_infrastructure/Day16-Track2-Assignment/terraform/lab-key" \
  -N ""
```
Lệnh tạo ra 2 file trong thư mục `terraform/`:
- `lab-key` — private key (giữ bí mật, không commit lên git)
- `lab-key.pub` — public key (Terraform upload lên AWS)

---

## Phần 3: Cấu hình và triển khai Terraform

### 3.1: Lấy AMI ID của Amazon Linux 2023
```bash
aws ec2 describe-images \
  --region us-east-1 \
  --owners amazon \
  --filters "Name=name,Values=al2023-ami-*-x86_64" \
            "Name=state,Values=available" \
  --query "sort_by(Images, &CreationDate)[-1].ImageId" \
  --output text
# Kết quả ví dụ: ami-0102a36b3e9d5e4df
```

### 3.2: Cập nhật main.tf
Mở `terraform/main.tf`, tìm block GPU Node và cập nhật:

```hcl
# Xóa block data "aws_ami" "deep_learning" { ... } nếu có

resource "aws_instance" "gpu_node" {
  ami           = "ami-0102a36b3e9d5e4df"  # AMI ID vừa lấy ở bước 3.1
  instance_type = "r5.2xlarge"              # 8 vCPU, 32GB RAM (~$0.504/giờ)
  ...
}
```

> **Tại sao không dùng Deep Learning AMI?** Deep Learning AMI chỉ tương thích với GPU instance (g4dn, p3...). Với CPU instance như `r5.2xlarge`, phải dùng Amazon Linux 2023 thông thường.

> **Tại sao r5.2xlarge?** Instance này có 8 vCPU và 32GB RAM, không cần quota đặc biệt (khác với GPU instance g4dn.xlarge), đủ mạnh để chạy gradient boosting ML.

### 3.3: Set biến môi trường và khởi tạo Terraform
```powershell
# Set HF token (dùng "dummy" nếu không chạy vLLM)
export TF_VAR_hf_token="dummy"

# Vào thư mục terraform
cd "d:\Documents\AI\track2_AI_infrastructure\Day16-Track2-Assignment\terraform"

# Khởi tạo
terraform init
```

### 3.4: Triển khai
```bash
terraform apply
# Gõ "yes" khi được hỏi
# Quá trình mất khoảng 10-15 phút (NAT Gateway tạo chậm nhất)
```

Sau khi xong, lưu lại các thông số output:
```
alb_dns_name      = "ai-inference-alb-xxxx.us-east-1.elb.amazonaws.com"
bastion_public_ip = "xx.xx.xx.xx"
endpoint_url      = "http://..."
gpu_private_ip    = "10.0.10.xx"
```

---

## Phần 4: Kết nối vào CPU Node

### 4.1: Cấu trúc kết nối
CPU Node nằm trong Private Subnet, không có IP public. Phải SSH qua Bastion Host:
```
Máy local → SSH → Bastion (ubuntu@PUBLIC_IP) → SSH → CPU Node (ec2-user@PRIVATE_IP)
```

**Username quan trọng:**
- Bastion dùng **Ubuntu AMI** → username: `ubuntu`
- CPU Node dùng **Amazon Linux 2023** → username: `ec2-user`

### 4.2: Copy private key lên Bastion
```bash
# Chạy trên máy local
scp -i "d:/Documents/AI/track2_AI_infrastructure/Day16-Track2-Assignment/terraform/lab-key" \
    "d:/Documents/AI/track2_AI_infrastructure/Day16-Track2-Assignment/terraform/lab-key" \
    ubuntu@<BASTION_PUBLIC_IP>:~/lab-key
```

### 4.3: SSH vào Bastion
```bash
ssh -i "d:/Documents/AI/track2_AI_infrastructure/Day16-Track2-Assignment/terraform/lab-key" \
    ubuntu@<BASTION_PUBLIC_IP>
```

### 4.4: Từ Bastion SSH vào CPU Node
```bash
# Fix permission cho key (bắt buộc)
chmod 600 ~/lab-key

# SSH vào CPU Node
ssh -i ~/lab-key ec2-user@<CPU_PRIVATE_IP>
```

### 4.5: Xác nhận đúng máy
```bash
# Kiểm tra instance type (IMDSv2 — cần token)
TOKEN=$(curl -s -X PUT "http://169.254.169.254/latest/api/token" \
  -H "X-aws-ec2-metadata-token-ttl-seconds: 21600")
curl -s -H "X-aws-ec2-metadata-token: $TOKEN" \
  http://169.254.169.254/latest/meta-data/instance-type
# Kết quả: r5.2xlarge

# Kiểm tra tài nguyên
nproc        # 8 CPUs
free -h      # ~30GB RAM
```

> **Lưu ý:** Sau khi `terraform apply` nếu instance type sai (vẫn hiện t3.micro), cần stop/start lại instance để AWS áp dụng thay đổi:
> ```bash
> aws ec2 stop-instances --region us-east-1 --instance-ids <INSTANCE_ID>
> aws ec2 wait instance-stopped --region us-east-1 --instance-ids <INSTANCE_ID>
> aws ec2 start-instances --region us-east-1 --instance-ids <INSTANCE_ID>
> ```

---

## Phần 5: Cài đặt môi trường ML và chạy Benchmark

### 5.1: Cài packages trên CPU Node
```bash
sudo dnf update -y
sudo dnf install -y python3 python3-pip
pip3 install xgboost scikit-learn pandas numpy
mkdir -p ~/ml-benchmark && cd ~/ml-benchmark
```

### 5.2: Copy benchmark script từ máy local lên CPU Node
Chạy trên máy local — copy lên Bastion trước:
```bash
scp -i "d:/Documents/AI/track2_AI_infrastructure/Day16-Track2-Assignment/terraform/lab-key" \
    "d:/Documents/AI/track2_AI_infrastructure/Day16-Track2-Assignment/benchmark.py" \
    ubuntu@<BASTION_PUBLIC_IP>:~/benchmark.py

ssh -i "d:/Documents/AI/track2_AI_infrastructure/Day16-Track2-Assignment/terraform/lab-key" \
    ubuntu@<BASTION_PUBLIC_IP>
```

Từ Bastion copy sang CPU Node:
```bash
scp -i ~/lab-key ~/benchmark.py ec2-user@<CPU_PRIVATE_IP>:/home/ec2-user/ml-benchmark/
```

### 5.3: Tải dataset từ Kaggle
```bash
pip3 install kaggle
mkdir -p ~/.kaggle

# Tạo file credentials Kaggle (lấy từ kaggle.com → Settings → API → Create Token)
cat > ~/.kaggle/kaggle.json << 'EOF'
{"username": "YOUR_KAGGLE_USERNAME", "key": "YOUR_KAGGLE_API_KEY"}
EOF
chmod 600 ~/.kaggle/kaggle.json

# Tải dataset Credit Card Fraud Detection
kaggle datasets download -d mlg-ulb/creditcardfraud --unzip -p ~/ml-benchmark/
```

### 5.4: Chạy benchmark
```bash
python3 /home/ec2-user/ml-benchmark/benchmark.py
```

**Kết quả mong đợi trên r5.2xlarge:**

| Metric | Kết quả |
|---|---|
| Thời gian load data | |
| Thời gian training | |
| Best iteration | |
| AUC-ROC | |
| Accuracy | |
| F1-Score | |
| Precision | |
| Recall | |
| Inference latency (1 row) | |
| Inference throughput (1000 rows) | |

---

## Phần 6: Kiểm tra Chi phí

Sau 1 giờ triển khai, kiểm tra billing:
1. AWS Console → **Billing and Cost Management** → **Bills**
2. Chụp màn hình thể hiện chi phí EC2, NAT Gateway, ALB.

**Ước tính chi phí 1 giờ (us-east-1):**

| Dịch vụ | Chi phí/giờ |
|---|---|
| EC2 r5.2xlarge (CPU Node) | ~$0.504 |
| EC2 t3.micro (Bastion) | ~$0.010 |
| NAT Gateway | ~$0.045 |
| ALB | ~$0.008 |
| **Tổng** | **~$0.57/giờ** |

---

## Phần 7: Tiêu chí nộp bài

1. **Screenshot terminal** chạy `python3 benchmark.py` với đầy đủ output.
2. **Screenshot AWS Billing** sau 1 giờ triển khai.
3. **Mã nguồn** thư mục `terraform/` đã chỉnh sửa.
4. **Báo cáo ngắn** (5–10 dòng): giải thích lý do dùng CPU thay GPU, nhận xét kết quả.

---

## Phần 8: Dọn dẹp tài nguyên (BẮT BUỘC)

```bash
cd "d:\Documents\AI\track2_AI_infrastructure\Day16-Track2-Assignment\terraform"
terraform destroy
# Gõ "yes" — quá trình mất 3-5 phút
```

Sau khi destroy, kiểm tra lại để chắc chắn không còn tài nguyên nào tính tiền:
```bash
# Kiểm tra EC2 instances
aws ec2 describe-instances --region us-east-1 \
  --filters "Name=instance-state-name,Values=running,pending,stopping,stopped" \
  --query "Reservations[].Instances[].{Name:Tags[?Key=='Name']|[0].Value,State:State.Name}" \
  --output table

# Kiểm tra Load Balancer
aws elbv2 describe-load-balancers --region us-east-1 \
  --query "LoadBalancers[].{Name:LoadBalancerName,State:State.Code}" \
  --output table

# Kiểm tra NAT Gateway
aws ec2 describe-nat-gateways --region us-east-1 \
  --filter "Name=state,Values=available,pending,deleting" \
  --query "NatGateways[].{ID:NatGatewayId,State:State}" \
  --output table
```

Nếu vẫn còn tài nguyên sót (trường hợp Terraform destroy không xóa hết), xóa thủ công:
```bash
# Xóa EC2 instance
aws ec2 terminate-instances --region us-east-1 --instance-ids <INSTANCE_ID>

# Xóa ALB
aws elbv2 delete-load-balancer --region us-east-1 --load-balancer-arn <ALB_ARN>

# Xóa NAT Gateway
aws ec2 delete-nat-gateway --region us-east-1 --nat-gateway-id <NAT_ID>
```

> **Kết quả mong đợi:** Cả 3 lệnh check trên đều không trả về output — nghĩa là đã sạch hoàn toàn.

---

## Lỗi thường gặp và cách xử lý

| Lỗi | Nguyên nhân | Cách fix |
|---|---|---|
| `aws: command not found` | PATH chưa cập nhật | Mở terminal mới sau khi cài AWS CLI |
| `terraform: command not found` | PATH chưa cập nhật | Mở terminal mới sau khi cài Terraform |
| `InvalidParameterCombination: not eligible for Free Tier` | Tài khoản ở Free Plan | Activate full access trong AWS Account settings |
| `FreeTierRestrictionError` | Tài khoản chưa upgrade | Vào Billing → kích hoạt thanh toán đầy đủ |
| `Permission denied (publickey)` khi SSH vào Bastion | Sai username | Dùng `ubuntu` (không phải `ec2-user`) cho Bastion |
| `Permission denied (publickey)` khi SSH vào CPU Node | Key chưa có trên Bastion | Copy `lab-key` lên Bastion, chạy `chmod 600 ~/lab-key` |
| Instance type vẫn là t3.micro sau khi đổi | Cần restart | Stop → Start instance trên AWS |
| `curl metadata` không trả về gì | AMI dùng IMDSv2 | Dùng token: `TOKEN=$(curl -s -X PUT ...)` |
| Tài nguyên vẫn còn sau `terraform destroy` | AWS xóa chậm hoặc state lệch | Chờ 2-3 phút hoặc xóa thủ công bằng AWS CLI |
