resource "aws_lightsail_instance" "tradeone" {
  name              = var.instance_name
  availability_zone = var.availability_zone
  blueprint_id      = var.blueprint_id
  bundle_id         = var.lightsail_bundle_id
  key_pair_name     = var.key_pair_name
}

resource "aws_lightsail_static_ip" "tradeone" {
  name = "${var.instance_name}-ip"
}

resource "aws_lightsail_static_ip_attachment" "tradeone" {
  static_ip_name = aws_lightsail_static_ip.tradeone.name
  instance_name  = aws_lightsail_instance.tradeone.name
}

resource "aws_lightsail_instance_public_ports" "tradeone" {
  instance_name = aws_lightsail_instance.tradeone.name

  port_info {
    protocol  = "tcp"
    from_port = 80
    to_port   = 80
    cidrs     = ["0.0.0.0/0"]
  }

  port_info {
    protocol  = "tcp"
    from_port = 443
    to_port   = 443
    cidrs     = ["0.0.0.0/0"]
  }

  port_info {
    protocol  = "tcp"
    from_port = 22
    to_port   = 22
    cidrs     = [var.admin_ssh_cidr]
  }
}

resource "aws_cloudwatch_log_group" "tradeone_prod" {
  name              = "/tradeone/prod"
  retention_in_days = var.log_retention_days
}
