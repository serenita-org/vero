# CLI Reference

### Network and storage

#### `--network`

**[required]** The network to use, one of `mainnet`, `gnosis`, `hoodi`, `chiado`, `custom`.

`custom` is a special case where Vero loads the network spec from the file specified using `--network-custom-config-path`

___

#### `--network-custom-config-path`

Path to a custom network configuration file.

___

#### `--data-dir`

The directory to use for storing persistent data. Defaults to `/vero/data`.

### Beacon nodes and attestation consensus

#### `--beacon-node-urls`

**[required]** A comma-separated list of beacon node URLs, e.g. `http://beacon-node-1:5052,http://beacon-node-2:5052,http://beacon-node-3:5052`

Vero [uses multiple beacon nodes](../reference/using_multiple_beacon_nodes.md) for most tasks like achieving attestation consensus,
producing blocks, and submitting duties.

??? note "More information"

    There are certain operations where only a single beacon node
    is used. In these cases, Vero will default to the first beacon node
    in your list – unless its score drops (e.g., it goes offline or
    responds slowly). If that happens, Vero automatically fails over
    to the next highest-scoring beacon node.

    Single-node operations include:

    - Fetching duties
    - Publishing validator registrations to MEV relays
      - To avoid overloading relays with duplicate registrations, only one
        beacon node is used.
      - For this reason it's important that your first listed beacon node
        is connected to mev-boost (or commit-boost) and all the relays you
        intend to use.
    - Subscribing to the beacon chain event stream

___

#### `--beacon-node-urls-proposal`

A comma-separated list of beacon node URLs —e.g. `http://beacon-node-1:5052,http://beacon-node-2:5052,http://beacon-node-3:5052`—
to exclusively use for block proposals. When performing a block proposal duty,
only these beacon nodes will be used to produce and publish blocks.

___

#### `--attestation-consensus-threshold`

Specifies how many beacon nodes must agree on the attestation data
before the validators proceed to attest.

Defaults to a majority of beacon nodes (>50%) agreeing.

??? question "When should the default be overridden?"

    There are situations in which you may want to change the default:

    - When running against a large client-diverse set of beacon nodes
      where a lower threshold (like 3 out of 6 beacon nodes agreeing)
      may be sufficient to avoid single-client bugs.
    - To further minimize the risk of attesting to a wrong chain. If running
      against 5 different client implementations, you could increase
      the default majority threshold (3) to an even higher value like 4 or 5.
    - To temporarily increase your level of safety, e.g. around
      network upgrades when client bugs are more likely.

___

#### `--ignore-spec-mismatch`

Ignores a mismatch between spec values returned by a beacon node and
spec values included in Vero (which normally prevents such beacon nodes
from being used).

This flag can be used when a beacon node does not yet support new spec
values (e.g. for upcoming network upgrades).

___

#### `--stateless-block-proposal`

By default, Vero fetches and publishes a self-built Gloas payload envelope through the beacon node that produced the block.
Enable this flag to request the envelope, blobs and KZG proofs during block production and publish them through all configured proposal beacon nodes (or all regular beacon nodes if none are configured).
With multiple nodes, another node can publish the payload even if the producing node goes offline after returning the block.
Transferring the full contents increases bandwidth usage. Builder bids and pre-Gloas proposals are unaffected.

___

#### `--force-json-wire-format`

Forces Vero to use JSON encoding in Beacon API requests.

JSON is less performant but can make debugging issues easier.

### Validator keys and signing

#### `--remote-signer-url`

URL of the remote signer, e.g. `http://remote-signer:9000`.
If provided, Vero automatically handles duties for all validator keys
present on the remote signer.

!!! note ""

    This flag is mutually exclusive with `--enable-keymanager-api`.
    One of the two must be specified as the validator key source.

___

#### `--enable-keymanager-api`

Enables Vero's [Keymanager API](../usage/keymanager_api.md).

!!! note ""

    This flag is mutually exclusive with `--remote-signer-url`.
    One of the two must be specified as the validator key source.

___

#### `--keymanager-api-token-file-path`

Path to a file containing the bearer token used for Keymanager API
authentication. If no path is provided, a file called
`keymanager-api-token.txt` will be created in Vero's data directory.

___

#### `--keymanager-api-address`

The Keymanager API server listen address. Defaults to `localhost`.

___

#### `--keymanager-api-port`

The Keymanager API server port number. Defaults to `8001`.

___

#### `--enable-doppelganger-detection`

Enables doppelganger detection during startup.

??? note "More information"

    When enabled, Vero pauses its validator duties for up to three epochs
    while it scans the network for attestations (or any other signs that
    your validator keys are already active elsewhere). If activity is
    detected, Vero aborts startup.

    Do not rely on this as your only protection against running the same
    keys in two places—it's a best‑effort safeguard only.

    **Notes**

    - You may need to explicitly enable liveness tracking on your primary
    connected beacon node.
    - Keys hot‑loaded via the Keymanager API become active immediately;
    doppelganger detection will only be attempted on Vero's next startup.
    - Operational Tip: Restart Vero in the final slots of an epoch to
    minimize missed attestations.

### Block proposals

#### `--fee-recipient`

**[required]** The fee recipient address to use during block proposals.

Can be set individually for each validator through the [Keymanager API](../usage/keymanager_api.md).

___

#### `--graffiti`

The graffiti string to use during block proposals. Defaults to an empty string.

Can be set individually for each validator through the [Keymanager API](../usage/keymanager_api.md).

___

#### `--gas-limit`

The gas limit preference used for validator registrations (pre-Gloas) and proposer preferences (post-Gloas).

Can be set individually for each validator through the [Keymanager API](../usage/keymanager_api.md).

When this flag is omitted, Vero follows the optional `GAS_LIMIT_SCHEDULE` in the
network configuration after Gloas, as described in [EIP-8261](https://eips.ethereum.org/EIPS/eip-8261).
Before Gloas, or when no entry is active, Vero uses the network defaults below.

An explicit `--gas-limit` or per-validator Keymanager setting takes precedence
over the schedule. Values above the active recommendation produce a warning and
are still honored. Deleting a Keymanager override restores the CLI preference,
or the scheduled/network default if the flag is omitted. The Keymanager gas limit
GET endpoint reports the effective preference for the current slot.

??? note "Default values"

    | Network  | Gas Limit |
    |:---------|----------:|
    | mainnet  |  60000000 |
    | gnosis   |  17000000 |
    | hoodi    |  60000000 |
    | chiado   |  17000000 |
    | custom   | 100000000 |

### External builders

#### `--use-external-builder`

Provide this flag to submit validator registrations to external builders.

___

#### `--builder-urls`

A comma-separated list of external builder URLs that connected beacon nodes contact for bids, e.g. `https://builder-a.com,https://builder-b.net`.

Append a `#0x…` fragment to override a builder's request authentication data for all validators on this Vero instance.
Vero uses hostname-derived authentication data for URLs without an override.

See the [Sidecars section](../usage/mev.md#sidecars) for an example of an auth data override.

___

#### `--builder-boost-factor`

A percentage multiplier applied to externally built blocks when comparing their value
to locally built blocks. The externally built block is only chosen if its value,
post-multiplication, is higher than the locally built block's value.

Defaults to `90`. This means an externally built block must be
~11% more valuable to be chosen over a locally built block.

___

#### `--builder-min-bid`

The minimum value of a builder bid required to be included. In GWei.
Defaults to `0`.

___

#### `--builder-max-execution-payment`

The maximum allowed value of a trusted payment from an external builder bid.
In GWei. Defaults to `0`.

### Metrics and logging

#### `--metrics-address`

The metrics server listen address. Defaults to `localhost`.

___

#### `--metrics-port`

The metrics server listen port. Defaults to `8000`.

___

#### `--log-level`

The logging level to use, one of `CRITICAL, ERROR, WARNING, INFO, DEBUG`. Defaults to `INFO`.

### Timeouts {#timeouts}

Specify each timeout as a positive integer in milliseconds. Each setting applies
to all configured nodes or signers of that type. Longer waits during a duty
leave less time for fallback within the same slot.

For total HTTP request timeouts of 5000 ms or more, aiohttp rounds the
deadline up to the next whole second. This can add up to one second to the wait.

#### Beacon node connections and startup

**`--timeout-beacon-node-connect-ms`** (default **1000 ms**)

Limits the time to establish a new connection. Connection time counts toward
the total request timeout. Raising this limit alone cannot extend the total
timeout.

**`--timeout-beacon-node-request-ms`** (default **10000 ms**)

Sets the default total time for a request, including reading the response.
This covers duty and validator lookups and block publication.
Requests with their own timeouts override this default.
Block production and liveness checks only have a connection timeout.

**`--timeout-beacon-node-init-ms`** (default **300000 ms**, or 5 minutes)

How long Vero waits for enough beacon nodes to initialize before aborting
startup.

**`--timeout-beacon-node-event-stream-ms`** (default **60000 ms**)

Limits the time between reads from the event stream. Keepalives reset the
timer. After a timeout, Vero waits 10 seconds before reconnecting.

**`--timeout-beacon-node-block-root-ms`** (default **1000 ms**)

Limits the head block root lookup when a sync committee duty runs without a
head event.

#### Attestation data and checkpoint confirmation

After a head event, Vero first looks for matching attestation data. The
checkpoint confirmation timer starts only after Vero finds a match.
If either step times out, Vero falls back to requiring
`--attestation-consensus-threshold` nodes to agree on the full attestation data,
even if the block root differs from the head event. Both steps and the fallback
share a deadline at the start of the next slot.

**`--timeout-beacon-node-attestation-data-ms`** (default **500 ms**)

Applies to each individual request for attestation data. A single request can
time out and trigger a warning even if checkpoint confirmation succeeds.

**`--timeout-beacon-node-attestation-data-head-match-ms`** (default **500 ms**)

Limits the total time, including retries, for any node to return attestation
data whose block root matches the head event. Increasing the per-request
timeout alone leaves this limit unchanged.

**`--timeout-beacon-node-checkpoint-confirmation-ms`** (default **1000 ms**)

Limits the total time for enough nodes to confirm both the source and target
checkpoints. Increase it to allow more retries, or increase
`--timeout-beacon-node-attestation-data-ms` to give each attempt more time.

#### Block proposal

**`--timeout-beacon-node-block-production-soft-ms`** (defaults to **half the pre-Gloas attestation deadline**)

Sets the deadline for comparing block values, measured from slot start.
If all nodes respond sooner, Vero selects the best usable block immediately.
If none is usable by the deadline, Vero takes the first usable block that
arrives afterward.

**`--timeout-beacon-node-block-publication-ms`** (default **1000 ms**)

Limits how long Vero waits for a self-built Gloas block to be published before
fetching its payload envelope. If the wait expires, publication continues in
the background.

#### Remote signer

**`--timeout-remote-signer-low-priority-ms`** (default **10000 ms**)

Applies to public key retrieval and low-priority signing requests. These
include selection proofs, aggregates, sync contributions, validator
registrations, payload attestations and execution payload envelopes.

**`--timeout-remote-signer-high-priority-ms`** (default **5000 ms**)

Applies to signing blocks, RANDAO reveals, attestations and sync committee
messages.

**`--timeout-remote-signer-healthcheck-ms`** (default **1000 ms**)

Limits each remote signer health check. A timeout lowers the signer’s health
score.

### Dangerous flags

??? danger "Expand"

    The flags below should not be used under normal circumstances.

    ??? danger "`----DANGER----disable-slashing-detection`"

        ⚠️ **_This flag is extremely dangerous and should not be provided to Vero under normal circumstances._**

        **_Do not provide this flag unless you fully understand its implications!_**

        Disables Vero's proactive slashing detection.

        With this flag provided, Vero will keep attesting and producing blocks
        even if it detects some of its managed validators have been slashed.
