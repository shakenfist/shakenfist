import time

import setproctitle
from shakenfist_utilities import logs  # noreorder

from shakenfist.network import network
from shakenfist.daemons.network import floating_ip_reaper
from shakenfist.daemons.network import maintain
from shakenfist.daemons.network import mtus
from shakenfist.daemons.network import stray_nics
from shakenfist.daemons.network import workitem
from shakenfist.config import config
from shakenfist.daemons import daemon
from shakenfist import exceptions
from shakenfist import mariadb
from shakenfist.node import Node
from shakenfist.util import concurrency as util_concurrency
from shakenfist.util import exceptions as util_exceptions
from shakenfist.util import network as util_network


LOG, _ = logs.setup(__name__)


def node_job_classes():
    """The long-running jobs this node's sf-net runs, by name.

    The stray interface reaper runs on the network node only. It walks every
    active network in the cluster, reading each one's interfaces and their
    instances' state, and deletes the strays; nothing about it is local to
    the node running it. Run by sf-net on every node, it repeated the same
    cluster-wide sweep once per node every 30 seconds -- on sfcbr about 3
    of the ~3.6 FindNetworkInterfaces calls a second it cost (#4072) -- and
    the nodes raced each other to delete the same interfaces. The network
    node already owns the cluster-wide network work, so a cluster without
    one has no networks for strays to be left on.
    """
    classes = {
        'fip-reaper': floating_ip_reaper.Job,
        'maintain': maintain.Job,
        'mtus': mtus.Job,
        'net-worker': workitem.Job,
    }
    if config.NODE_IS_NETWORK_NODE:
        classes['stray-nics'] = stray_nics.Job
    return classes


def reset_network_queues(node_uuid):
    """Clear the claims this node's previous sf-net left on its queues.

    A stopping sf-net gives back the claims on work it had not started, but
    one which crashed, or was killed while an operation ran, cannot. Those
    claims were left for the cluster's stuck-row reaper, which only acts once
    they are CLUSTER_OP_STUCK_THRESHOLD (30 minutes) old, and every request
    for the same work in the meantime was deduplicated onto the stranded
    operation (#4660). Only this node's sf-net drains these queues, and its
    dispatcher has not started yet, so a claim on one belongs to a process
    which has stopped. sf-net re-runs an operation it dequeues in executing,
    so clearing the claim is all an interrupted one needs.

    Best effort: a queue which cannot be reset is left to the reaper.
    """
    for queue_name in workitem.dispatcher_queue_names(node_uuid):
        try:
            mariadb.restart_work_queue(queue_name)
        except Exception as e:
            util_exceptions.ignore_exception(
                f'resetting network work queue {queue_name}', e)


class Monitor(daemon.WorkerPoolDaemon):
    def _run_inner(self):
        last_defer_message = 0
        last_length = 0

        job_classes = node_job_classes()

        while daemon.check_abort_path(self.abort_path):
            self.wait_for_nodelock()

            try:
                self.reap_workers()

                if time.time() - last_length > 10:
                    # Caught here rather than by the broad handler
                    # below, which wraps the worker (re)start loop too.
                    # This read feeds a debug log and nothing else, and
                    # since issue 5019 it raises rather than answering
                    # zeros, so sharing that handler let an advisory
                    # metric abort the iteration before a dead worker
                    # was restarted.
                    try:
                        processing, queued, deferred = (
                            mariadb.get_work_queue_length(config.NODE_NAME))
                        LOG.with_fields({
                            'processing': processing,
                            'queued': queued,
                            'deferred': deferred
                        }).debug('Queue length')
                    except exceptions.DatabaseUnavailable as e:
                        LOG.with_fields({'error': str(e)}).debug(
                            'Could not read queue length')
                    last_length = time.time()

                for job_name in job_classes:
                    needs_start = False

                    if not self.cluster_stable():
                        if time.time() - last_defer_message > 10:
                            LOG.info(
                                'Cluster not yet stable, deferring maintenance')
                            last_defer_message = time.time()
                        continue

                    if job_name not in self.workers:
                        needs_start = True
                    elif not self.workers[job_name]['thread'].is_alive():
                        needs_start = True
                        self.workers[job_name]['thread'].join(0.2)

                    if needs_start:
                        self.start_job(
                            job_classes[job_name], [job_name], job_name)

            except Exception as e:
                util_exceptions.ignore_exception('network worker', e)

            self.idle(5)


def main():
    util_exceptions.install_exception_tracking()
    daemon.write_pid_file('net')
    procname = daemon.process_name('net')
    setproctitle.setproctitle(procname)

    while True:
        n = Node.from_db(config.NODE_NAME)
        if n:
            break
        LOG.info('Waiting for node record to be available')
        time.sleep(1)
    n.set_daemon_state('net', Node.DAEMON_STATE_RUNNING)

    while not daemon.health_check_nodelock():
        LOG.info('Waiting for nodelock daemon to be healthy')
        time.sleep(1)
    LOG.info('nodelock daemon reports healthy')

    # If I am the network node, I need some setup
    start_time = time.time()
    if config.NODE_IS_NETWORK_NODE:
        LOG.info('Network node pre-start is running')

        # Bootstrap the floating network in the Networks table
        network.floating_network()
        subst = {
            'egress_bridge': util_network.get_safe_interface_name(
                'egr-br-%s' % config.NODE_EGRESS_NIC),
            'egress_nic': config.NODE_EGRESS_NIC
        }

        if not util_network.check_for_interface(subst['egress_bridge']):
            # NOTE(mikal): Adding the physical interface to the physical bridge
            # is considered outside the scope of the orchestration software as
            # it will cause the node to lose network connectivity. So instead
            # all we do is create a bridge if it doesn't exist and the wire
            # everything up to it. We can do egress NAT in that state, even if
            # floating IPs don't work.
            #
            # No locking as read only
            fn = network.floating_network()
            subst['master_float'] = fn.ipam.get_address_at_index(1)
            subst['netmask'] = fn.netmask

            # We need to copy the MTU of the interface we are bridging to
            # or weird networking things happen.
            mtu = util_network.get_interface_mtu(config.NODE_EGRESS_NIC)

            util_network.create_interface(
                subst['egress_bridge'], 'bridge', '', mtu=mtu)

            util_concurrency.execute(
                'ip link set %(egress_bridge)s up' % subst)
            util_network.add_address_to_interface(
                None, subst['master_float'], subst['netmask'],
                subst['egress_bridge'])

            util_concurrency.execute(
                'iptables -w 10 -A FORWARD -o %(egress_nic)s '
                '-i %(egress_bridge)s -j ACCEPT' % subst)
            util_concurrency.execute(
                'iptables -w 10 -A FORWARD -i %(egress_nic)s '
                '-o %(egress_bridge)s -j ACCEPT' % subst)
            util_concurrency.execute(
                'iptables -w 10 -t nat -A POSTROUTING '
                '-o %(egress_nic)s -j MASQUERADE' % subst)

    # The dispatcher names its queues from config.NODE_UUID, which the
    # monitor would otherwise only resolve once it starts. Resolve it here,
    # so that the queues reset are the ones the dispatcher drains.
    if not config.NODE_UUID:
        config.NODE_UUID = str(n.uuid)
    reset_network_queues(config.NODE_UUID)

    duration = time.time() - start_time
    LOG.info(f'Startup tasks took {duration:.2f} seconds')

    m = Monitor('net')
    m.run()

    daemon.force_clean_exit()
