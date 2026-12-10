# MEV Configuration

## Post-Gloas

After the Gloas fork, sidecars no longer _need_ to be used. Instead,
you can use Vero's `--builder-urls` CLI flag to specify a list of
builder URLs that the beacon nodes handling block proposals will contact.

Besides the existing `--builder-boost-factor` flag, you can also use
the new `--builder-min-bid` flag to set a minimum accepted bid value,
and `--builder-max-execution-payment` to set your **trusted** execution
payment limits.

### MEV and multiple beacon nodes

Vero sends the same builder configuration to each beacon node it asks to
produce a block. Each node considers bids received over p2p alongside bids
it requests from the configured builders and compares eligible bids with
its locally built block. Vero requests candidate blocks in parallel and
selects the highest-value usable block it receives before its production
timeout. If none has arrived by then, Vero takes the first usable response.

By default, Vero uses the initialized nodes from `--beacon-node-urls` for
block production. If you set `--beacon-node-urls-proposal`, Vero produces and
publishes blocks through that list. Make sure the nodes handling block
production can reach the builder URLs you configure.

```mermaid
flowchart RL

%% VC<->CL
Lighthouse <--> Vero
Lodestar <--> Vero
Teku <--> Vero

%% CL<->EL
B1(Builder 1) <--> Lighthouse
B1(Builder 1) <--> Lodestar
B1(Builder 1) <--> Teku

B2(Builder 2) <--> Lighthouse
B2(Builder 2) <--> Lodestar
B2(Builder 2) <--> Teku

B3(Builder 3) <--> Lighthouse
B3(Builder 3) <--> Lodestar
B3(Builder 3) <--> Teku

style Vero fill:#11497E,stroke:#000000
style B1 fill:#11497E,stroke:#000000
style B2 fill:#11497E,stroke:#000000
style B3 fill:#11497E,stroke:#000000
```

### Sidecars

#### Commit-Boost

Append Commit-Boost's delegate public key to its URL in `--builder-urls`.
Replace `0x<delegate-public-key>` with the full `0x`-prefixed public key
that Commit-Boost logs at startup.

```sh
--builder-urls=http://commit-boost:8000#0x<delegate-public-key>
```

In this example, Vero signs requests to Commit-Boost using the delegate public
key as authentication data.

See the [Commit-Boost ePBS setup guide](https://commit-boost.github.io/commit-boost-client/get_started/epbs/#setup) for more details.

#### MEV-Boost

In Vero's `--builder-urls`, add one entry per relay. Use the same MEV-Boost
address that the beacon nodes reach in each entry, with a `#0x…` fragment
containing the hex-encoded relay hostname. If a relay has custom
`auth_data` in MEV-Boost, use those bytes for its fragment instead.
MEV-Boost uses the signed value to route each request to the matching relay.

This example routes requests to `relay-a.example.com` and
`relay-b.example.com` through the same MEV-Boost instance.

```sh
--builder-urls=http://mev-boost:18550#0x72656c61792d612e6578616d706c652e636f6d,http://mev-boost:18550#0x72656c61792d622e6578616d706c652e636f6d
```

See the [MEV-Boost Gloas setup guide](https://www.mev-boost.org/gloas#setup) for more details.

___

## Pre-Gloas

When it comes to MEV, Vero behaves like a traditional validator client – it
does not communicate directly with MEV relays.
Instead, connected beacon nodes should handle that role through
sidecars like
[mev-boost](https://github.com/flashbots/mev-boost){:target="_blank"} or [Commit-Boost](https://www.commit-boost.org/){:target="_blank"}.

```mermaid
flowchart RL

Lighthouse <--> Vero
mev-boost <--> Lighthouse
RA(Relay A) <--> mev-boost
RB(Relay C) <--> mev-boost
RC(Relay B) <--> mev-boost

style Vero fill:#11497E,stroke:#000000
```

If you want Vero to use external builders when proposing
blocks, all you need to do is pass the
`--use-external-builder` CLI flag. With this flag,
Vero will regularly register its connected validators
with MEV relays.

### MEV and multiple beacon nodes

For validator registrations, Vero uses a single beacon node
to avoid overwhelming MEV relays with duplicate registrations.
It selects the currently highest-scoring connected node.

When node scores are equal, this defaults to the first URL in
`--beacon-node-urls`.
If that beacon node's score drops (e.g. due to downtime or slow responses),
Vero automatically fails over to the next highest-scoring beacon node.

Therefore, ensure all connected beacon nodes are configured to reach
all MEV relays you intend to use.

There are multiple choices you can make
when it comes to setting this up in a multi-client environment.

#### Option 1: Point all beacon nodes to a single mev-boost instance:

```mermaid
flowchart RL

%% VC<->CL
Lighthouse <--> Vero
Lodestar <--> Vero
Teku <--> Vero

%% CL<->EL
mev-boost <--> Lighthouse
mev-boost <--> Lodestar
mev-boost <--> Teku

style Vero fill:#11497E,stroke:#000000
```

#### Option 2: Deploy a separate mev-boost instance for each client pair:

```mermaid
flowchart RL

%% VC<->CL
Lighthouse <--> Vero
Lodestar <--> Vero
Teku <--> Vero

%% CL<->EL
MB1(mev-boost 1) <--> Lighthouse
MB2(mev-boost 2) <--> Lodestar
MB3(mev-boost 3) <--> Teku

style Vero fill:#11497E,stroke:#000000
```
