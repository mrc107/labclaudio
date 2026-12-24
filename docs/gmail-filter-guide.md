# Optional: let Gmail sort your shops' mail (advanced)

You do not need this. Without it, the Shops page finds shop mail by the sender address only. That works, but it also picks up receipts and other mail from the same shop. A Gmail label lets you say exactly which mails count.

1. In Gmail open Settings > See all settings > Filters and Blocked Addresses > Create a new filter.
2. In the From field type the shop's address. Use one filter per shop, or put several addresses in the same field separated by OR.
3. Press Create filter, tick "Apply the label", choose New label and name it exactly `<prefix>z_general`, using the prefix you will type on the Shops page (for example `shop/z_general`; the slash makes it a nested label).
4. Also tick "Skip the Inbox" only if you want to read shop mail inside soundClaudio only.
5. Press Create filter.
6. On the Shops page open Settings > Gmail access, type the same prefix (for example `shop/`) in the prefix box and press Save prefix.

## What this changes

soundClaudio will look at the mail carrying your labels instead of guessing from the sender address. Nothing is deleted or moved in Gmail by soundClaudio itself; "Skip the Inbox" is a Gmail filter option that only hides new shop mail from your Gmail inbox.

## Undo

Delete the filter in Gmail (Settings > Filters and Blocked Addresses > delete), then clear the prefix box in the Shops page's Settings and press Save prefix.
