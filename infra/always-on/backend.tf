terraform {
  backend "s3" {
    bucket       = "tradeone-tfstate-338115406494-us-east-2"
    key          = "always-on/lightsail/terraform.tfstate"
    region       = "us-east-2"
    encrypt      = true
    use_lockfile = true
  }
}
