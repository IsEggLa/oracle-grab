import os, sys, datetime
from zoneinfo import ZoneInfo
import oci

def log(m):
    print(datetime.datetime.now(ZoneInfo('Asia/Hong_Kong')).isoformat(), m, flush=True)

cfg = {
    'user': os.environ['OCI_USER'],
    'fingerprint': os.environ['OCI_FINGERPRINT'],
    'tenancy': os.environ['OCI_TENANCY'],
    'region': os.environ['OCI_REGION'],
    'key_content': os.environ['OCI_PRIVATE_KEY'],
    'timeout': (10, 60),
}
oci.config.validate_config(cfg)
compute = oci.core.ComputeClient(cfg)
net = oci.core.VirtualNetworkClient(cfg)
identity = oci.identity.IdentityClient(cfg)
tenancy = cfg['tenancy']
ssh_pub = os.environ['SSH_PUBLIC_KEY'].strip()

try:
    ad = identity.list_availability_domains(tenancy).data[0].name
    subnets = [sn for v in net.list_vcns(tenancy).data
               for sn in net.list_subnets(tenancy, vcn_id=v.id).data]
    subnet = next((s for s in subnets if not s.prohibit_public_ip_on_vnic), subnets[0])
    images = compute.list_images(
        tenancy, operating_system='Canonical Ubuntu',
        shape='VM.Standard.A1.Flex', sort_by='TIMECREATED',
        sort_order='DESC').data
    img = next(i for i in images
               if '24.04' in i.display_name and 'aarch64' in i.display_name)
    existing = [i for i in compute.list_instances(tenancy).data
                if i.lifecycle_state not in ('TERMINATED', 'TERMINATING')]
    a1 = [i for i in existing if i.shape == 'VM.Standard.A1.Flex']
    total = sum(i.shape_config.ocpus for i in a1)
    if total >= 2:
        log(f'Already {total} OCPU A1. GRAB COMPLETE')
        sys.exit(3)
    name = 'tcm-oracle-1' if not a1 else 'tcm-oracle-2'
    details = oci.core.models.LaunchInstanceDetails(
        availability_domain=ad, compartment_id=tenancy, display_name=name,
        shape='VM.Standard.A1.Flex',
        shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
            ocpus=1, memory_in_gbs=6),
        source_details=oci.core.models.InstanceSourceViaImageDetails(
            image_id=img.id, boot_volume_size_in_gbs=50),
        create_vnic_details=oci.core.models.CreateVnicDetails(
            subnet_id=subnet.id, assign_public_ip=True),
        metadata={'ssh_authorized_keys': ssh_pub})
    inst = compute.launch_instance(details).data
    log(f'SUCCESS launched {name}')
    if total + 1 >= 2:
        log('GRAB COMPLETE')
        sys.exit(3)
    sys.exit(4)
except oci.exceptions.ServiceError as e:
    log(f'{e.status} {e.code} {str(e.message)[:120]}')
    if 'capacity' in str(e.message).lower() or e.status in (429, 500):
        sys.exit(0)
    log('Non-retryable error')
    sys.exit(2)
except Exception as e:
    # Transient network/SDK errors must not kill the 5-hour loop;
    # the workflow counts consecutive failures and only stops if persistent.
    log(f'Transient error {type(e).__name__}: {str(e)[:120]}')
    sys.exit(1)
